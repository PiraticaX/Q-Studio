"""Circuits (QSIR documents with version history), conversion and the gate catalogue."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field
from starlette.responses import Response

from qstudio_quantum.gates import gate_catalogue
from qstudio_quantum.generators import GENERATORS, generate
from qstudio_quantum.parsers import parse_source
from qstudio_quantum.qsir import Circuit, QSIRError, circuit_metrics, layers, validate

from ..db import Json
from ..http import ApiError, Ctx, api, not_found
from ..services.access import require_project
from ..services.events import activity, audit


def parse_qsir(doc: dict) -> Circuit:
    try:
        c = Circuit.from_dict(doc)
        warnings = validate(c)
    except QSIRError as e:
        raise ApiError(422, "invalid_circuit", str(e), {"op_id": e.op_id})
    c.metadata["validation_warnings"] = warnings
    return c


class CircuitBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    qsir: dict | None = None
    source: str | None = Field(default=None, max_length=2_000_000)
    framework: str | None = None


class CircuitUpdate(BaseModel):
    qsir: dict
    base_version: int
    message: str = Field(default="", max_length=500)
    name: str | None = Field(default=None, min_length=1, max_length=120)


class ConvertCodeBody(BaseModel):
    source: str = Field(max_length=2_000_000)
    framework: Literal["qiskit", "cirq", "pennylane", "openqasm"] | None = None


class ConvertCircuitBody(BaseModel):
    qsir: dict
    target: Literal["qiskit", "cirq", "pennylane", "openqasm2", "openqasm3", "qsir"]


class ValidateBody(BaseModel):
    qsir: dict


def _circuit_out(c: dict) -> dict:
    circ = Circuit.from_dict(c["qsir"])
    out = dict(c)
    out["metrics"] = circuit_metrics(circ)
    return out


@api("GET", "/api/v1/gates", auth="optional")
def gates(ctx: Ctx):
    return {"gates": gate_catalogue(), "targets": list(GENERATORS)}


@api("POST", "/api/v1/convert/code-to-circuit", body=ConvertCodeBody)
def code_to_circuit(ctx: Ctx):
    res = parse_source(ctx.body.source, ctx.body.framework)
    out = res.to_dict()
    if res.circuit is not None:
        out["metrics"] = circuit_metrics(res.circuit)
        out["layers"] = layers(res.circuit)
    return out


@api("POST", "/api/v1/convert/circuit-to-code", body=ConvertCircuitBody)
def circuit_to_code(ctx: Ctx):
    c = parse_qsir(ctx.body.qsir)
    return generate(c, ctx.body.target).to_dict()


@api("POST", "/api/v1/circuits/validate", body=ValidateBody)
def validate_circuit(ctx: Ctx):
    try:
        c = Circuit.from_dict(ctx.body.qsir)
        warnings = validate(c)
    except QSIRError as e:
        return {"valid": False, "error": str(e), "op_id": e.op_id}
    return {"valid": True, "warnings": warnings, "metrics": circuit_metrics(c), "layers": layers(c),
            "content_hash": c.content_hash()}


@api("GET", "/api/v1/projects/{project_id}/circuits")
def list_circuits(ctx: Ctx):
    with ctx.tx(readonly=True) as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"))
        rows = t.fetch("""SELECT c.*, u.display_name AS author FROM circuits c JOIN users u ON u.id = c.created_by
                          WHERE c.project_id = $1 AND c.deleted_at IS NULL ORDER BY c.updated_at DESC""", p["id"])
    return {"circuits": [_circuit_out(r) for r in rows]}


@api("POST", "/api/v1/projects/{project_id}/circuits", body=CircuitBody, scope="write")
def create_circuit(ctx: Ctx):
    b: CircuitBody = ctx.body
    conversion = None
    if b.qsir is not None:
        c = parse_qsir(b.qsir)
        source_fw = c.metadata.get("source_framework", "visual")
    elif b.source is not None:
        res = parse_source(b.source, b.framework)
        if res.circuit is None:
            raise ApiError(422, "conversion_failed", "No circuit could be extracted from the source", res.to_dict())
        c = res.circuit
        conversion = {k: v for k, v in res.to_dict().items() if k != "circuit"}
        source_fw = res.framework
    else:
        c = Circuit(num_qubits=2, num_clbits=2, name=b.name)
        source_fw = "visual"
    c.name = b.name
    doc = c.to_dict()
    with ctx.tx() as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"), "project.edit", allow_archived=False)
        row = t.fetchone("""INSERT INTO circuits (project_id, workspace_id, name, qsir, source_framework, content_hash, created_by)
                            VALUES ($1,$2,$3,$4,$5,$6,$7) RETURNING *""", p["id"], p["workspace_id"], b.name, Json(doc),
                         source_fw, c.content_hash(), ctx.user_id)
        t.execute("""INSERT INTO circuit_versions (circuit_id, workspace_id, version, qsir, content_hash, message, author_id)
                     VALUES ($1,$2,1,$3,$4,'Created',$5)""", row["id"], p["workspace_id"], Json(doc), c.content_hash(), ctx.user_id)
        activity(t, p, ctx.user_id, "circuit.created", {"name": b.name, "circuit_id": str(row["id"])})
    out = _circuit_out(row)
    out["conversion"] = conversion
    return {"circuit": out}


def _load(t, ctx: Ctx, perm: str = "project.read"):
    c = t.fetchone("SELECT * FROM circuits WHERE id = $1 AND deleted_at IS NULL", ctx.uuid_param("circuit_id"))
    if not c:
        raise not_found("Circuit")
    p = require_project(t, ctx.user_id, c["project_id"], perm, allow_archived=perm == "project.read")
    return c, p


@api("GET", "/api/v1/circuits/{circuit_id}")
def get_circuit(ctx: Ctx):
    with ctx.tx(readonly=True) as t:
        c, p = _load(t, ctx)
    out = _circuit_out(c)
    out["layers"] = layers(Circuit.from_dict(c["qsir"]))
    out["project"] = {"id": p["id"], "name": p["name"], "my_role": p["my_role"]}
    return {"circuit": out}


@api("PUT", "/api/v1/circuits/{circuit_id}", body=CircuitUpdate, scope="write")
def update_circuit(ctx: Ctx):
    b: CircuitUpdate = ctx.body
    circ = parse_qsir(b.qsir)
    with ctx.tx() as t:
        c, p = _load(t, ctx, "project.edit")
        if b.base_version != c["version"]:
            raise ApiError(409, "version_conflict", "This circuit was changed by someone else. Reload before saving.",
                           {"current_version": c["version"]})
        if b.name:
            circ.name = b.name
        doc = circ.to_dict()
        h = circ.content_hash()
        if h == c["content_hash"] and not b.name:
            return {"circuit": _circuit_out(c), "unchanged": True}
        nv = c["version"] + 1
        row = t.fetchone("""UPDATE circuits SET qsir = $2, content_hash = $3, version = $4, name = coalesce($5, name)
                            WHERE id = $1 RETURNING *""", c["id"], Json(doc), h, nv, b.name)
        t.execute("""INSERT INTO circuit_versions (circuit_id, workspace_id, version, qsir, content_hash, message, author_id)
                     VALUES ($1,$2,$3,$4,$5,$6,$7)""", c["id"], c["workspace_id"], nv, Json(doc), h, b.message, ctx.user_id)
        t.execute("UPDATE projects SET updated_at = now() WHERE id = $1", p["id"])
        activity(t, p, ctx.user_id, "circuit.saved", {"circuit_id": str(c["id"]), "version": nv})
    return {"circuit": _circuit_out(row)}


@api("DELETE", "/api/v1/circuits/{circuit_id}", scope="write")
def delete_circuit(ctx: Ctx):
    with ctx.tx() as t:
        c, p = _load(t, ctx, "project.edit")
        t.execute("UPDATE circuits SET deleted_at = now() WHERE id = $1", c["id"])
        activity(t, p, ctx.user_id, "circuit.deleted", {"name": c["name"]})
    return {"ok": True}


@api("GET", "/api/v1/circuits/{circuit_id}/versions")
def circuit_versions(ctx: Ctx):
    with ctx.tx(readonly=True) as t:
        c, _ = _load(t, ctx)
        rows = t.fetch("""SELECT v.version, v.content_hash, v.message, v.created_at, u.display_name AS author,
                                 jsonb_array_length(v.qsir->'operations') AS operations
                          FROM circuit_versions v JOIN users u ON u.id = v.author_id WHERE v.circuit_id = $1
                          ORDER BY v.version DESC""", c["id"])
    return {"versions": rows}


@api("GET", "/api/v1/circuits/{circuit_id}/versions/{version}")
def circuit_version(ctx: Ctx):
    with ctx.tx(readonly=True) as t:
        c, _ = _load(t, ctx)
        row = t.fetchone("SELECT * FROM circuit_versions WHERE circuit_id = $1 AND version = $2::int", c["id"], ctx.params["version"])
        if not row:
            raise not_found("Version")
    return {"version": row}


@api("GET", "/api/v1/circuits/{circuit_id}/export")
def export_circuit(ctx: Ctx):
    fmt = ctx.query.get("format", "qsir")
    mode = "dark" if ctx.query.get("theme") == "dark" else "light"
    with ctx.tx() as t:
        c, p = _load(t, ctx)
        if "export" not in p["my_permissions"]:
            raise ApiError(403, "forbidden", "Your role does not allow exports")
        audit(t, ctx, "export.circuit", target_type="circuit", target_id=c["id"], workspace_id=p["workspace_id"],
              details={"format": fmt})
    circ = Circuit.from_dict(c["qsir"])
    if fmt in ("svg", "png", "pdf"):
        from ..services.render import circuit_image
        data = circuit_image(c["qsir"], fmt, mode, c["name"])
        mt = {"svg": "image/svg+xml", "png": "image/png", "pdf": "application/pdf"}[fmt]
        return Response(data, media_type=mt, headers={"Content-Disposition": f'attachment; filename="{_fn(c["name"])}.{fmt}"'})
    if fmt not in GENERATORS:
        raise ApiError(400, "invalid_format", f"Unsupported format '{fmt}'")
    g = generate(circ, fmt)
    return Response(g.code, media_type="text/plain; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{g.filename}"',
                             "X-QStudio-Fidelity": g.fidelity,
                             "X-QStudio-Warnings": str(len(g.warnings))})


def _fn(name: str) -> str:
    import re
    return re.sub(r"[^A-Za-z0-9_-]+", "_", name)[:60] or "circuit"
