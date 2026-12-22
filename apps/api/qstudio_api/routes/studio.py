"""Saved plots (visualisations), datasets, algorithm library, dashboard and health."""
from __future__ import annotations

import csv
import io
import json
import time
from typing import Literal

from pydantic import BaseModel, Field
from starlette.responses import Response

from qstudio_quantum.algorithms import LIBRARY, catalogue
from qstudio_quantum.generators import generate
from qstudio_quantum.qsir import circuit_metrics

from ..db import Json
from ..http import ApiError, Ctx, api, not_found
from ..services.access import require_project, require_workspace
from ..services.billing import check_project_quota, org_plan, usage_summary
from ..services.events import activity, audit
from ..services.render import THEME_VERSION
from ..services.storage import sha256
from .jobs import load_result


class PlotBody(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    kind: Literal["line", "bar", "scatter", "histogram", "heatmap", "surface", "scatter3d", "probability",
                  "convergence", "comparison", "bloch", "qsphere", "density"] = "line"
    config: dict
    job_id: str | None = None


class DatasetBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    format: Literal["csv", "json"] = "csv"
    content: str = Field(max_length=10_000_000)


class FromJobBody(BaseModel):
    job_id: str
    name: str | None = None


# ------------------------------------------------------------- visualisations
@api("GET", "/api/v1/projects/{project_id}/plots")
def list_plots(ctx: Ctx):
    with ctx.tx(readonly=True) as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"))
        return {"plots": t.fetch("""SELECT v.*, u.display_name AS author FROM visualisations v JOIN users u ON u.id = v.created_by
                                    WHERE v.project_id = $1 ORDER BY v.updated_at DESC""", p["id"])}


@api("POST", "/api/v1/projects/{project_id}/plots", body=PlotBody)
def save_plot(ctx: Ctx):
    b: PlotBody = ctx.body
    raw = json.dumps(b.config, sort_keys=True)
    if len(raw) > 5_000_000:
        raise ApiError(413, "plot_too_large", "Plot data exceeds 5 MB; save the data as a dataset instead")
    with ctx.tx() as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"), "project.edit")
        row = t.fetchone("""INSERT INTO visualisations (project_id, workspace_id, job_id, kind, title, config, data_hash, theme_version, created_by)
                            VALUES ($1,$2,$3::uuid,$4,$5,$6,$7,$8,$9) RETURNING *""", p["id"], p["workspace_id"], b.job_id, b.kind,
                         b.title, Json(b.config), sha256(raw.encode()), THEME_VERSION, ctx.user_id)
        activity(t, p, ctx.user_id, "plot.saved", {"title": b.title, "kind": b.kind})
    return {"plot": row}


@api("PUT", "/api/v1/plots/{plot_id}", body=PlotBody)
def update_plot(ctx: Ctx):
    b: PlotBody = ctx.body
    with ctx.tx() as t:
        v = t.fetchone("SELECT * FROM visualisations WHERE id = $1", ctx.uuid_param("plot_id"))
        if not v:
            raise not_found("Plot")
        require_project(t, ctx.user_id, v["project_id"], "project.edit")
        row = t.fetchone("""UPDATE visualisations SET title = $2, kind = $3, config = $4, data_hash = $5 WHERE id = $1 RETURNING *""",
                         v["id"], b.title, b.kind, Json(b.config), sha256(json.dumps(b.config, sort_keys=True).encode()))
    return {"plot": row}


@api("GET", "/api/v1/plots/{plot_id}")
def get_plot(ctx: Ctx):
    with ctx.tx(readonly=True) as t:
        v = t.fetchone("SELECT * FROM visualisations WHERE id = $1", ctx.uuid_param("plot_id"))
        if not v:
            raise not_found("Plot")
        require_project(t, ctx.user_id, v["project_id"])
    return {"plot": v}


@api("DELETE", "/api/v1/plots/{plot_id}")
def delete_plot(ctx: Ctx):
    with ctx.tx() as t:
        v = t.fetchone("SELECT * FROM visualisations WHERE id = $1", ctx.uuid_param("plot_id"))
        if not v:
            raise not_found("Plot")
        require_project(t, ctx.user_id, v["project_id"], "project.edit")
        t.execute("DELETE FROM visualisations WHERE id = $1", v["id"])
    return {"ok": True}


# -------------------------------------------------------------------- datasets
def _parse_dataset(fmt: str, content: str) -> tuple[list[str], list[dict]]:
    if fmt == "csv":
        rows = list(csv.DictReader(io.StringIO(content)))
        if not rows:
            raise ApiError(422, "empty_dataset", "CSV has no data rows")
        cols = list(rows[0].keys())
        conv = []
        for r in rows[:200_000]:
            out = {}
            for k, v in r.items():
                try:
                    out[k] = float(v) if v not in (None, "") else None
                except ValueError:
                    out[k] = v
            conv.append(out)
        return cols, conv
    data = json.loads(content)
    if not isinstance(data, list) or not data or not isinstance(data[0], dict):
        raise ApiError(422, "invalid_dataset", "JSON datasets must be a non-empty array of objects")
    return list(data[0].keys()), data[:200_000]


@api("GET", "/api/v1/projects/{project_id}/datasets")
def list_datasets(ctx: Ctx):
    with ctx.tx(readonly=True) as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"))
        return {"datasets": t.fetch("""SELECT id, name, format, columns, row_count, size_bytes, content_hash, source_job_id, created_at
                                       FROM datasets WHERE project_id = $1 ORDER BY created_at DESC""", p["id"])}


@api("POST", "/api/v1/projects/{project_id}/datasets", body=DatasetBody)
def upload_dataset(ctx: Ctx):
    b: DatasetBody = ctx.body
    try:
        cols, rows = _parse_dataset(b.format, b.content)
    except (json.JSONDecodeError, csv.Error) as e:
        raise ApiError(422, "invalid_dataset", f"Could not parse dataset: {e}")
    with ctx.tx() as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"), "project.edit")
        did = t.fetchval("""INSERT INTO datasets (project_id, workspace_id, name, format, columns, row_count, data, size_bytes, content_hash, created_by)
                            VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10) RETURNING id""", p["id"], p["workspace_id"], b.name, b.format,
                         Json(cols), len(rows), Json(rows), len(b.content.encode()), sha256(b.content.encode()), ctx.user_id)
        activity(t, p, ctx.user_id, "dataset.uploaded", {"name": b.name, "rows": len(rows)})
    return {"id": did, "columns": cols, "row_count": len(rows)}


@api("POST", "/api/v1/projects/{project_id}/datasets/from-job", body=FromJobBody)
def dataset_from_job(ctx: Ctx):
    with ctx.tx() as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"), "project.edit")
        j = t.fetchone("SELECT * FROM execution_jobs WHERE id = $1::uuid AND project_id = $2", ctx.body.job_id, p["id"])
        if not j:
            raise not_found("Job")
        payload = load_result(t, j["id"]) or {}
        r = payload.get("result") or {}
        if r.get("counts"):
            total = sum(r["counts"].values())
            rows = [{"bitstring": k, "count": v, "frequency": v / total, "probability": (r.get("probabilities") or {}).get(k)}
                    for k, v in sorted(r["counts"].items())]
        elif r.get("probabilities"):
            rows = [{"bitstring": k, "probability": v} for k, v in sorted(r["probabilities"].items())]
        elif payload.get("variational", {}).get("history"):
            rows = payload["variational"]["history"]
        else:
            raise ApiError(422, "no_tabular_data", "This job has no counts, probabilities or optimisation history")
        content = json.dumps(rows)
        name = ctx.body.name or f"results-{str(j['id'])[:8]}"
        did = t.fetchval("""INSERT INTO datasets (project_id, workspace_id, name, format, columns, row_count, data, size_bytes, content_hash,
                                                  source_job_id, created_by)
                            VALUES ($1,$2,$3,'json',$4,$5,$6,$7,$8,$9,$10) RETURNING id""", p["id"], p["workspace_id"], name,
                         Json(list(rows[0].keys())), len(rows), Json(rows), len(content), sha256(content.encode()), j["id"], ctx.user_id)
    return {"id": did, "row_count": len(rows)}


@api("GET", "/api/v1/datasets/{dataset_id}")
def get_dataset(ctx: Ctx):
    with ctx.tx(readonly=True) as t:
        d = t.fetchone("SELECT * FROM datasets WHERE id = $1", ctx.uuid_param("dataset_id"))
        if not d:
            raise not_found("Dataset")
        p = require_project(t, ctx.user_id, d["project_id"])
    if ctx.query.get("format") == "csv":
        if "export" not in p["my_permissions"]:
            raise ApiError(403, "forbidden", "Your role does not allow exports")
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=d["columns"])
        w.writeheader()
        for r in d["data"] or []:
            w.writerow({k: r.get(k) for k in d["columns"]})
        return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{d["name"]}.csv"'})
    return {"dataset": d}


@api("DELETE", "/api/v1/datasets/{dataset_id}")
def delete_dataset(ctx: Ctx):
    with ctx.tx() as t:
        d = t.fetchone("SELECT * FROM datasets WHERE id = $1", ctx.uuid_param("dataset_id"))
        if not d:
            raise not_found("Dataset")
        require_project(t, ctx.user_id, d["project_id"], "project.edit")
        t.execute("DELETE FROM datasets WHERE id = $1", d["id"])
    return {"ok": True}


# ------------------------------------------------------------------ algorithms
@api("GET", "/api/v1/algorithms", auth="optional")
def algorithms(ctx: Ctx):
    return {"algorithms": catalogue()}


class BuildBody(BaseModel):
    params: dict = Field(default_factory=dict)


@api("POST", "/api/v1/algorithms/{algo_id}/build", body=BuildBody)
def build_algorithm(ctx: Ctx):
    a = LIBRARY.get(ctx.params["algo_id"])
    if not a:
        raise not_found("Algorithm")
    try:
        c = a.build(ctx.body.params)
    except (ValueError, KeyError) as e:
        raise ApiError(422, "invalid_parameters", str(e))
    g = generate(c, "qiskit")
    return {"algorithm": a.meta(), "circuit": c.to_dict(), "metrics": circuit_metrics(c), "code": g.to_dict()}


class CloneBody(BaseModel):
    workspace_id: str
    params: dict = Field(default_factory=dict)
    name: str | None = Field(default=None, max_length=120)


@api("POST", "/api/v1/algorithms/{algo_id}/clone", body=CloneBody)
def clone_algorithm(ctx: Ctx):
    import uuid as _uuid
    from .projects import write_file
    a = LIBRARY.get(ctx.params["algo_id"])
    if not a:
        raise not_found("Algorithm")
    try:
        c = a.build(ctx.body.params)
    except (ValueError, KeyError) as e:
        raise ApiError(422, "invalid_parameters", str(e))
    code = generate(c, "qiskit")
    with ctx.tx() as t:
        ws = require_workspace(t, ctx.user_id, _uuid.UUID(ctx.body.workspace_id), "project.create")
        check_project_quota(t, ws["organisation_id"])
        name = ctx.body.name or a.name
        p = t.fetchone("""INSERT INTO projects (workspace_id, owner_id, name, description, framework, template, tags)
                          VALUES ($1,$2,$3,$4,'qiskit',$5,$6) RETURNING *""", ws["id"], ctx.user_id, name, a.summary,
                       f"algorithm:{a.id}", [a.category.lower().split()[0], "algorithm"])
        readme = (f"# {a.name}\n\n{a.summary}\n\n## Background\n\n{a.explanation}\n\n## Mathematics\n\n" +
                  "\n".join(f"$$ {m} $$" for m in a.math) + f"\n\n## Scope\n\n{a.scope}\n\n" +
                  "".join(f"* {l}\n" for l in a.limitations) +
                  f"\n## Parameters\n\n```json\n{json.dumps(ctx.body.params or {pp.name: pp.default for pp in a.params}, indent=2)}\n```\n")
        write_file(t, ctx, p, "README.md", readme.encode(), "text/markdown", None, create_only=True)
        if a.variational:
            workflow = {"schema":"qstudio.algorithm/1", "algorithm_id":a.id, "params":{**{pp.name:pp.default for pp in a.params}, **ctx.body.params}}
            write_file(t, ctx, p, "qstudio.algorithm.json", json.dumps(workflow, indent=2).encode(), "application/json", None, create_only=True)
            readme += "\n## Complete workflow\n\nUse Run library workflow in the project editor. Edit qstudio.algorithm.json to change algorithm parameters. Running src/main.py executes only the circuit preview; it does not perform training or optimisation.\n"
            # Keep the README written above immutable at revision 1; update by the normal versioned writer.
            write_file(t, ctx, p, "README.md", readme.encode(), "text/markdown", 1)
        write_file(t, ctx, p, "src/main.py", code.code.encode(), "text/x-python", None, create_only=True)
        doc = c.to_dict()
        cid = t.fetchval("""INSERT INTO circuits (project_id, workspace_id, name, qsir, source_framework, content_hash, created_by)
                            VALUES ($1,$2,$3,$4,'algorithm',$5,$6) RETURNING id""", p["id"], ws["id"], c.name, Json(doc),
                         c.content_hash(), ctx.user_id)
        t.execute("""INSERT INTO circuit_versions (circuit_id, workspace_id, version, qsir, content_hash, message, author_id)
                     VALUES ($1,$2,1,$3,$4,$5,$6)""", cid, ws["id"], Json(doc), c.content_hash(), f"Cloned from library: {a.id}", ctx.user_id)
        activity(t, p, ctx.user_id, "project.created", {"template": f"algorithm:{a.id}"})
        audit(t, ctx, "project.created", target_type="project", target_id=p["id"], workspace_id=ws["id"], details={"algorithm": a.id})
    return {"project_id": p["id"], "circuit_id": cid}


# ------------------------------------------------------------------ dashboard
@api("GET", "/api/v1/dashboard")
def dashboard(ctx: Ctx):
    import uuid as _uuid
    ws_q = ctx.query.get("workspace_id")
    with ctx.tx(readonly=True) as t:
        ws = require_workspace(t, ctx.user_id, _uuid.UUID(ws_q)) if ws_q else None
        cond, args = ("p.workspace_id = $1", [ws["id"]]) if ws else ("true", [])
        def q(sql: str, *extra):
            return t.fetch(sql.replace("{W}", cond), *args, *extra)
        recent_projects = q("""SELECT p.id, p.name, p.framework, p.updated_at, p.pinned, p.tags FROM projects p
                               WHERE {W} AND p.deleted_at IS NULL AND p.archived_at IS NULL ORDER BY p.pinned DESC, p.updated_at DESC LIMIT 8""")
        recent_experiments = q("""SELECT e.id, e.name, e.project_id, p.name AS project_name, e.updated_at,
                                    (SELECT count(*) FROM execution_jobs j WHERE j.experiment_id = e.id) AS job_count
                                  FROM experiments e JOIN projects p ON p.id = e.project_id WHERE {W} AND p.deleted_at IS NULL
                                  ORDER BY e.updated_at DESC LIMIT 8""")
        recent_jobs = q("""SELECT j.id, j.status, j.kind, j.backend, j.provider_id, j.shots, j.runtime_ms, j.created_at,
                                  j.project_id, p.name AS project_name FROM execution_jobs j JOIN projects p ON p.id = j.project_id
                           WHERE {W} AND p.deleted_at IS NULL ORDER BY j.created_at DESC LIMIT 10""")
        circuits = q("""SELECT c.id, c.name, c.project_id, p.name AS project_name, c.version, c.updated_at,
                               jsonb_array_length(c.qsir->'operations') AS operations, (c.qsir->>'num_qubits')::int AS qubits
                        FROM circuits c JOIN projects p ON p.id = c.project_id WHERE {W} AND c.deleted_at IS NULL AND p.deleted_at IS NULL
                        ORDER BY c.updated_at DESC LIMIT 8""")
        by_status = q("""SELECT j.status, count(*) AS n FROM execution_jobs j JOIN projects p ON p.id = j.project_id WHERE {W}
                         GROUP BY j.status ORDER BY n DESC""")
        by_framework = q("""SELECT coalesce(j.framework, CASE WHEN j.kind='algorithm' THEN 'library' ELSE 'visual' END) AS framework,
                                   count(*) AS n FROM execution_jobs j JOIN projects p ON p.id = j.project_id WHERE {W}
                            GROUP BY 1 ORDER BY n DESC""")
        by_backend = q("""SELECT j.provider_id, j.backend, count(*) AS n, avg(j.runtime_ms) AS avg_runtime_ms
                          FROM execution_jobs j JOIN projects p ON p.id = j.project_id WHERE {W} GROUP BY 1, 2 ORDER BY n DESC""")
        # PostgreSQL uses generate_series/date_trunc; the embedded desktop
        # runtime uses SQLite, which has no set-returning series function.
        if str(getattr(ctx.db, "path", "")).endswith(".sqlite3"):
            daily = q("""WITH RECURSIVE days(day) AS (
                           SELECT date('now', '-13 days')
                           UNION ALL
                           SELECT date(day, '+1 day') FROM days WHERE day < date('now')
                         )
                         SELECT days.day AS day, count(j.id) AS n
                         FROM days LEFT JOIN execution_jobs j
                           ON date(j.created_at) = days.day
                          AND j.project_id IN (SELECT p.id FROM projects p WHERE {W})
                         GROUP BY days.day ORDER BY days.day""")
        else:
            daily = q("""SELECT to_char(d.day, 'YYYY-MM-DD') AS day, count(j.id) AS n
                         FROM generate_series(date_trunc('day', now()) - interval '13 days', date_trunc('day', now()), interval '1 day') AS d(day)
                         LEFT JOIN execution_jobs j ON date_trunc('day', j.created_at) = d.day
                           AND j.project_id IN (SELECT p.id FROM projects p WHERE {W})
                         GROUP BY d.day ORDER BY d.day""")
        hardware = q("""SELECT j.id, j.provider_id, j.backend, j.status, j.provider_job_id, j.created_at FROM execution_jobs j
                        JOIN projects p ON p.id = j.project_id WHERE {W} AND j.provider_id <> 'qstudio_local'
                        ORDER BY j.created_at DESC LIMIT 10""")
        totals = t.fetchone(f"""SELECT
            (SELECT count(*) FROM projects p WHERE {cond} AND p.deleted_at IS NULL) AS projects,
            (SELECT count(*) FROM circuits c JOIN projects p ON p.id = c.project_id WHERE {cond} AND c.deleted_at IS NULL AND p.deleted_at IS NULL) AS circuits,
            (SELECT count(*) FROM experiments e JOIN projects p ON p.id = e.project_id WHERE {cond} AND p.deleted_at IS NULL) AS experiments,
            (SELECT count(*) FROM execution_jobs j JOIN projects p ON p.id = j.project_id WHERE {cond}) AS jobs,
            (SELECT coalesce(sum(j.shots),0) FROM execution_jobs j JOIN projects p ON p.id = j.project_id WHERE {cond} AND j.status='succeeded') AS shots
            """, *args)
        activity_rows = t.fetch(f"""SELECT a.action, a.details, a.ts, u.display_name AS actor, p.name AS project_name, a.project_id
                                    FROM project_activity a JOIN projects p ON p.id = a.project_id LEFT JOIN users u ON u.id = a.actor_id
                                    WHERE {cond} ORDER BY a.ts DESC LIMIT 15""", *args)
        notes = t.fetch("SELECT * FROM notifications WHERE user_id = $1 AND archived_at IS NULL ORDER BY created_at DESC LIMIT 6", ctx.user_id)
        usage = plan = None
        if ws:
            usage = usage_summary(t, ws["organisation_id"])
            pl = org_plan(t, ws["organisation_id"])
            plan = {"id": pl["plan_id"], "name": pl["plan_name"], "entitlements": pl["entitlements"]}
    return {"workspace": ws, "totals": totals, "recent_projects": recent_projects, "recent_experiments": recent_experiments,
            "recent_jobs": recent_jobs, "circuits": circuits, "jobs_by_status": by_status, "framework_usage": by_framework,
            "backend_usage": by_backend, "daily_jobs": daily, "hardware_jobs": hardware, "activity": activity_rows,
            "notifications": notes, "usage": usage, "plan": plan, "generated_at": time.time()}


# --------------------------------------------------------------------- health
REQUIRED_SCHEMA_VERSION = 10

@api("GET", "/healthz", auth="none")
def healthz(ctx: Ctx):
    return {"status": "ok"}


@api("GET", "/readyz", auth="none")
def readyz(ctx: Ctx):
    try:
        ms = ctx.db.ping()
        with ctx.db.tx(readonly=True) as t:
            ver = t.fetchval("SELECT max(version) FROM schema_migrations")
    except Exception:  # Connection errors may contain private configuration.
        return Response(json.dumps({"status": "unavailable", "code": "database_check_failed"}), status_code=503,
                        media_type="application/json")
    # A deployed database may be ahead after a compatible migration. Only an
    # older (or uninitialised) schema should block readiness.
    if ver is None or ver < REQUIRED_SCHEMA_VERSION:
        return Response(json.dumps({"status": "unavailable", "code": "schema_version_mismatch",
                                    "schema_version": ver, "required_schema_version": REQUIRED_SCHEMA_VERSION}), status_code=503,
                        media_type="application/json")
    return {"status": "ready", "database_ms": round(ms, 2), "schema_version": ver}


@api("GET", "/build-info", auth="none")
def build_info(ctx: Ctx):
    """Expose a non-sensitive build identifier for release diagnostics."""
    import json as _json
    path = ctx.settings.web_dist / "build-manifest.json"
    if not path.is_file():
        return {"status": "unavailable", "code": "web_build_manifest_missing"}
    try:
        data = _json.loads(path.read_text())
    except Exception:
        return {"status": "unavailable", "code": "web_build_manifest_invalid"}
    return {"status": "ready", "build_id": data.get("build_id"), "format": data.get("format")}
