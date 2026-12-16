"""Projects, files, versions, members (sharing), comments and activity."""
from __future__ import annotations

import base64
import hashlib
import json
import posixpath
import re
import uuid
from typing import Literal

from pydantic import BaseModel, Field

from ..db import Json, Tx
from ..http import ApiError, Ctx, api, forbidden, not_found
from ..services.access import ROLE_RANK, require_project, require_workspace
from ..services.billing import check_project_quota
from ..services.events import activity, audit, notify
from ..services.storage import sha256
from ..services.templates import TEMPLATES, template_files

TEXT_EXT = {".xyz", ".smi", ".smiles", ".py", ".qasm", ".md", ".txt", ".json", ".csv", ".toml", ".yaml", ".yml", ".ipynb", ".cfg", ".ini", ".lock", ".log"}
BINARY_EXT = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".svg": "image/svg+xml", ".pdf": "application/pdf",
              ".npz": "application/octet-stream", ".parquet": "application/octet-stream"}
MIME = {".py": "text/x-python", ".qasm": "text/x-qasm", ".md": "text/markdown", ".json": "application/json",
        ".csv": "text/csv", ".ipynb": "application/x-ipynb+json", ".toml": "application/toml", ".yaml": "text/yaml",
        ".yml": "text/yaml"}
_PATH_RE = re.compile(r"^[A-Za-z0-9_\-. /]+$")


def clean_path(path: str) -> str:
    p = (path or "").strip().replace("\\", "/")
    if not p or len(p) > 512 or p.startswith("/") or "\x00" in p:
        raise ApiError(422, "invalid_path", "Path must be relative and at most 512 characters")
    norm = posixpath.normpath(p)
    if norm.startswith("..") or norm == "." or "/../" in f"/{norm}/":
        raise ApiError(422, "invalid_path", "Path traversal is not allowed")
    if not _PATH_RE.match(norm) or any(part.startswith(".") and part not in (".gitignore",) for part in norm.split("/")):
        raise ApiError(422, "invalid_path", "Paths may contain letters, digits, '-', '_', '.', '/' and spaces; hidden files are not allowed")
    if norm.count("/") > 12:
        raise ApiError(422, "invalid_path", "Directory nesting too deep")
    ext = posixpath.splitext(norm)[1].lower()
    if ext not in TEXT_EXT and ext not in BINARY_EXT:
        raise ApiError(415, "file_type", f"File type '{ext or '(none)'}' is not allowed")
    return norm


class ProjectBody(BaseModel):
    workspace_id: str
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=10000)
    template: Literal["blank", "qiskit", "pennylane", "cirq", "openqasm", "python"] = "qiskit"
    visibility: Literal["private", "workspace", "organisation"] = "workspace"
    tags: list[str] = Field(default_factory=list, max_length=20)


class ProjectPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=10000)
    visibility: Literal["private", "workspace", "organisation"] | None = None
    tags: list[str] | None = Field(default=None, max_length=20)
    pinned: bool | None = None
    framework: Literal["qiskit", "pennylane", "cirq", "openqasm", "python"] | None = None


class FileBody(BaseModel):
    path: str
    content: str = Field(default="", max_length=30_000_000)
    encoding: Literal["utf-8", "base64"] = "utf-8"
    base_revision: int | None = None  # optimistic concurrency: required when updating


class RenameBody(BaseModel):
    new_path: str


class VersionBody(BaseModel):
    label: str = Field(default="", max_length=200)


class ShareBody(BaseModel):
    email: str
    role: Literal["researcher", "developer", "viewer"] = "viewer"
    expires_in_days: int | None = Field(default=None, ge=1, le=365)


class CommentBody(BaseModel):
    body: str = Field(min_length=1, max_length=10000)
    target_type: Literal["project", "file", "circuit", "experiment", "job"] = "project"
    target_id: str | None = None
    anchor: dict = Field(default_factory=dict)
    parent_id: str | None = None


def _project_out(t: Tx, p: dict) -> dict:
    p = dict(p)
    p["stats"] = t.fetchone("""SELECT
        (SELECT count(*) FROM project_files f WHERE f.project_id = $1 AND f.deleted_at IS NULL) AS files,
        (SELECT count(*) FROM circuits c WHERE c.project_id = $1 AND c.deleted_at IS NULL) AS circuits,
        (SELECT count(*) FROM experiments e WHERE e.project_id = $1) AS experiments,
        (SELECT count(*) FROM execution_jobs j WHERE j.project_id = $1) AS jobs""", p["id"])
    p["owner"] = t.fetchone("SELECT id, display_name, email FROM users WHERE id = $1", p["owner_id"])
    return p


def write_file(t: Tx, ctx: Ctx, project: dict, path: str, data: bytes, mime: str, base_revision: int | None,
               create_only: bool = False) -> dict:
    from ..app_state import object_store
    path = clean_path(path)
    ext = posixpath.splitext(path)[1].lower()
    is_text = ext in TEXT_EXT
    if is_text:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            raise ApiError(422, "encoding", "Text files must be valid UTF-8")
        if ext == ".json" or ext == ".ipynb":
            try:
                json.loads(text or "null")
            except json.JSONDecodeError as e:
                raise ApiError(422, "invalid_json", f"{path} is not valid JSON: {e.msg} (line {e.lineno})")
    elif ext == ".png" and not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ApiError(415, "file_type", "File content does not match its PNG extension")
    elif ext in (".jpg", ".jpeg") and not data.startswith(b"\xff\xd8"):
        raise ApiError(415, "file_type", "File content does not match its JPEG extension")
    elif ext == ".pdf" and not data.startswith(b"%PDF"):
        raise ApiError(415, "file_type", "File content does not match its PDF extension")
    h = sha256(data)
    inline = is_text and len(data) <= ctx.settings.inline_file_bytes
    existing = t.fetchone("SELECT * FROM project_files WHERE project_id = $1 AND path = $2 AND deleted_at IS NULL FOR UPDATE",
                          project["id"], path)
    storage_key = None
    if not inline:
        storage_key = f"ws/{project['workspace_id']}/projects/{project['id']}/files/{uuid.uuid4()}"
        object_store().put(storage_key, data, mime)
    if existing:
        if create_only:
            raise ApiError(409, "file_exists", f"{path} already exists")
        if base_revision is None or base_revision != existing["revision"]:
            raise ApiError(409, "revision_conflict", "The file changed since you opened it. Reload to see the latest "
                           "version; your edits were not saved.", {"current_revision": existing["revision"]})
        if existing["content_hash"] == h:
            return existing
        row = t.fetchone("""UPDATE project_files SET content = $2, storage_key = $3, size_bytes = $4, content_hash = $5,
                            mime_type = $6, revision = revision + 1, updated_by = $7 WHERE id = $1 RETURNING *""",
                         existing["id"], data.decode() if inline else None, storage_key, len(data), h, mime, ctx.user_id)
    else:
        row = t.fetchone("""INSERT INTO project_files (project_id, workspace_id, path, content, storage_key, mime_type, size_bytes,
                            content_hash, created_by, updated_by) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$9) RETURNING *""",
                         project["id"], project["workspace_id"], path, data.decode() if inline else None, storage_key, mime,
                         len(data), h, ctx.user_id)
    t.execute("UPDATE projects SET updated_at = now() WHERE id = $1", project["id"])
    return row


def file_bytes(row: dict) -> bytes:
    from ..app_state import object_store
    if row["content"] is not None:
        return row["content"].encode()
    return object_store().get(row["storage_key"])


def _meta(row: dict) -> dict:
    return {k: row[k] for k in ("id", "path", "mime_type", "size_bytes", "content_hash", "revision", "created_at",
                                "updated_at", "updated_by")}


# ----------------------------------------------------------------- projects
@api("GET", "/api/v1/projects")
def list_projects(ctx: Ctx):
    ws = ctx.query.get("workspace_id")
    state = ctx.query.get("state", "active")
    search = (ctx.query.get("q") or "").strip()
    with ctx.tx(readonly=True) as t:
        conds = ["p.deleted_at IS NULL"]
        args: list = []
        if ws:
            args.append(ws)
            conds.append(f"p.workspace_id = ${len(args)}::uuid")
        conds.append("p.archived_at IS NULL" if state == "active" else "p.archived_at IS NOT NULL" if state == "archived" else "true")
        if search:
            args.append(f"%{search.lower()}%")
            conds.append(f"(lower(p.name) LIKE ${len(args)} OR lower(p.description) LIKE ${len(args)} OR ${len(args)} = ANY(SELECT '%'||lower(x)||'%' FROM unnest(p.tags) x))")
        args.append(ctx.q_int("limit", 100, hi=500))
        rows = t.fetch(f"""SELECT p.*, w.name AS workspace_name, u.display_name AS owner_name,
                              (SELECT max(created_at) FROM execution_jobs j WHERE j.project_id = p.id) AS last_run_at
                           FROM projects p JOIN workspaces w ON w.id = p.workspace_id JOIN users u ON u.id = p.owner_id
                           WHERE {' AND '.join(conds)} ORDER BY p.pinned DESC, p.updated_at DESC LIMIT ${len(args)}""", *args)
    return {"projects": rows}


@api("POST", "/api/v1/projects", body=ProjectBody, scope="write")
def create_project(ctx: Ctx):
    b: ProjectBody = ctx.body
    with ctx.tx() as t:
        ws = require_workspace(t, ctx.user_id, uuid.UUID(b.workspace_id), "project.create")
        check_project_quota(t, ws["organisation_id"])
        framework, files = template_files(b.template, b.name)
        p = t.fetchone("""INSERT INTO projects (workspace_id, owner_id, name, description, framework, template, visibility, tags, runtime)
                          VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9) RETURNING *""",
                       ws["id"], ctx.user_id, b.name.strip(), b.description, framework, b.template, b.visibility,
                       [x.strip()[:40] for x in b.tags if x.strip()],
                       Json({"python": "3.13", "engine": "qstudio-native 1.0.0"}))
        for path, content in files.items():
            mime = MIME.get(posixpath.splitext(path)[1], "text/plain")
            write_file(t, ctx, p, path, content.encode(), mime, None, create_only=True)
        activity(t, p, ctx.user_id, "project.created", {"template": b.template})
        audit(t, ctx, "project.created", target_type="project", target_id=p["id"], workspace_id=ws["id"])
        return {"project": _project_out(t, p)}


@api("GET", "/api/v1/projects/{project_id}")
def get_project(ctx: Ctx):
    with ctx.tx(readonly=True) as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"))
        out = _project_out(t, p)
        out["workspace"] = t.fetchone("SELECT id, name, kind, organisation_id FROM workspaces WHERE id = $1", p["workspace_id"])
        out["members"] = t.fetch("""SELECT u.id, u.email, u.display_name, pm.role_id, pm.expires_at FROM project_members pm
                                    JOIN users u ON u.id = pm.user_id WHERE pm.project_id = $1""", p["id"])
    return {"project": out}


@api("PATCH", "/api/v1/projects/{project_id}", body=ProjectPatch, scope="write")
def update_project(ctx: Ctx):
    vals = ctx.body.model_dump(exclude_unset=True)
    with ctx.tx() as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"), "project.edit")
        if "visibility" in vals and vals["visibility"] != p["visibility"] and p["my_role"] not in ("owner", "admin"):
            raise forbidden("Only owners and administrators can change visibility")
        for k, v in vals.items():
            if k == "tags":
                v = [x.strip()[:40] for x in v if x.strip()]
            if k == "name":
                v = v.strip()
            t.execute(f"UPDATE projects SET {k} = $2 WHERE id = $1", p["id"], v)  # k from fixed model fields
        activity(t, p, ctx.user_id, "project.updated", vals)
        if "name" in vals:
            audit(t, ctx, "project.renamed", target_type="project", target_id=p["id"], workspace_id=p["workspace_id"],
                  details={"from": p["name"], "to": vals["name"]})
        return {"project": _project_out(t, t.fetchone("SELECT * FROM projects WHERE id = $1", p["id"]))}


@api("POST", "/api/v1/projects/{project_id}/archive", scope="write")
def archive_project(ctx: Ctx):
    with ctx.tx() as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"), "project.delete")
        t.execute("UPDATE projects SET archived_at = now() WHERE id = $1", p["id"])
        activity(t, p, ctx.user_id, "project.archived")
        audit(t, ctx, "project.archived", target_type="project", target_id=p["id"], workspace_id=p["workspace_id"])
    return {"ok": True}


@api("POST", "/api/v1/projects/{project_id}/restore", scope="write")
def restore_project(ctx: Ctx):
    with ctx.tx() as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"), "project.delete")
        t.execute("UPDATE projects SET archived_at = NULL WHERE id = $1", p["id"])
        activity(t, p, ctx.user_id, "project.restored")
        audit(t, ctx, "project.restored", target_type="project", target_id=p["id"], workspace_id=p["workspace_id"])
    return {"ok": True}


@api("DELETE", "/api/v1/projects/{project_id}", scope="write")
def delete_project(ctx: Ctx):
    with ctx.tx() as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"), "project.delete")
        t.execute("UPDATE projects SET deleted_at = now() WHERE id = $1", p["id"])
        audit(t, ctx, "project.deleted", target_type="project", target_id=p["id"], workspace_id=p["workspace_id"],
              details={"name": p["name"]})
    return {"ok": True}


class DuplicateBody(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    workspace_id: str | None = None


@api("POST", "/api/v1/projects/{project_id}/duplicate", body=DuplicateBody, scope="write")
def duplicate_project(ctx: Ctx):
    with ctx.tx() as t:
        src = require_project(t, ctx.user_id, ctx.uuid_param("project_id"), "project.read")
        target_ws = uuid.UUID(ctx.body.workspace_id) if ctx.body.workspace_id else src["workspace_id"]
        ws = require_workspace(t, ctx.user_id, target_ws, "project.create")
        check_project_quota(t, ws["organisation_id"])
        name = (ctx.body.name or f"{src['name']} (copy)").strip()
        p = t.fetchone("""INSERT INTO projects (workspace_id, owner_id, name, description, framework, template, visibility, tags, runtime)
                          SELECT $2, $3, $4, description, framework, template, visibility, tags, runtime FROM projects WHERE id = $1
                          RETURNING *""", src["id"], ws["id"], ctx.user_id, name)
        t.execute("""INSERT INTO project_files (project_id, workspace_id, path, content, storage_key, mime_type, size_bytes, content_hash,
                                                created_by, updated_by)
                     SELECT $2, $3, path, content, storage_key, mime_type, size_bytes, content_hash, $4, $4
                     FROM project_files WHERE project_id = $1 AND deleted_at IS NULL""", src["id"], p["id"], ws["id"], ctx.user_id)
        for c in t.fetch("SELECT * FROM circuits WHERE project_id = $1 AND deleted_at IS NULL", src["id"]):
            cid = t.fetchval("""INSERT INTO circuits (project_id, workspace_id, name, qsir, source_framework, content_hash, created_by)
                                VALUES ($1,$2,$3,$4,$5,$6,$7) RETURNING id""", p["id"], ws["id"], c["name"], Json(c["qsir"]),
                             c["source_framework"], c["content_hash"], ctx.user_id)
            t.execute("""INSERT INTO circuit_versions (circuit_id, workspace_id, version, qsir, content_hash, message, author_id)
                         VALUES ($1,$2,1,$3,$4,'Duplicated',$5)""", cid, ws["id"], Json(c["qsir"]), c["content_hash"], ctx.user_id)
        activity(t, p, ctx.user_id, "project.duplicated", {"from": str(src["id"])})
        audit(t, ctx, "project.duplicated", target_type="project", target_id=p["id"], workspace_id=ws["id"],
              details={"source": str(src["id"])})
        return {"project": _project_out(t, p)}


@api("GET", "/api/v1/project-templates", auth="optional")
def templates(ctx: Ctx):
    return {"templates": [{"id": k, "framework": v["framework"], "files": sorted(v["files"])} for k, v in TEMPLATES.items()]}


# -------------------------------------------------------------------- files
@api("GET", "/api/v1/projects/{project_id}/files")
def list_files(ctx: Ctx):
    with ctx.tx(readonly=True) as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"))
        rows = t.fetch("""SELECT id, path, mime_type, size_bytes, content_hash, revision, updated_at FROM project_files
                          WHERE project_id = $1 AND deleted_at IS NULL ORDER BY path""", p["id"])
    return {"files": rows}


@api("GET", "/api/v1/projects/{project_id}/file")
def read_file(ctx: Ctx):
    path = clean_path(ctx.query.get("path", ""))
    with ctx.tx(readonly=True) as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"))
        row = t.fetchone("SELECT * FROM project_files WHERE project_id = $1 AND path = $2 AND deleted_at IS NULL", p["id"], path)
        if not row:
            raise not_found("File")
    data = file_bytes(row)
    out = _meta(row)
    ext = posixpath.splitext(path)[1].lower()
    if ext in TEXT_EXT:
        out.update(content=data.decode(), encoding="utf-8")
    else:
        out.update(content=base64.b64encode(data).decode(), encoding="base64")
    return {"file": out}


@api("PUT", "/api/v1/projects/{project_id}/file", body=FileBody, scope="write")
def put_file(ctx: Ctx):
    b: FileBody = ctx.body
    data = base64.b64decode(b.content) if b.encoding == "base64" else b.content.encode()
    path = clean_path(b.path)
    mime = MIME.get(posixpath.splitext(path)[1].lower()) or BINARY_EXT.get(posixpath.splitext(path)[1].lower(), "text/plain")
    with ctx.tx() as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"), "project.edit", allow_archived=False)
        before = t.fetchval("SELECT revision FROM project_files WHERE project_id = $1 AND path = $2 AND deleted_at IS NULL", p["id"], path)
        row = write_file(t, ctx, p, path, data, mime, b.base_revision)
        if before is None:
            activity(t, p, ctx.user_id, "file.created", {"path": path})
    return {"file": _meta(row)}


@api("POST", "/api/v1/projects/{project_id}/file/rename", body=RenameBody, scope="write")
def rename_file(ctx: Ctx):
    src = clean_path(ctx.query.get("path", ""))
    dst = clean_path(ctx.body.new_path)
    with ctx.tx() as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"), "project.edit", allow_archived=False)
        if t.fetchval("SELECT 1 FROM project_files WHERE project_id = $1 AND path = $2 AND deleted_at IS NULL", p["id"], dst):
            raise ApiError(409, "file_exists", f"{dst} already exists")
        n = t.execute("""UPDATE project_files SET path = $3, revision = revision + 1, updated_by = $4
                         WHERE project_id = $1 AND path = $2 AND deleted_at IS NULL""", p["id"], src, dst, ctx.user_id)
        if not n:
            raise not_found("File")
        activity(t, p, ctx.user_id, "file.renamed", {"from": src, "to": dst})
    return {"ok": True, "path": dst}


@api("DELETE", "/api/v1/projects/{project_id}/file", scope="write")
def delete_file(ctx: Ctx):
    path = clean_path(ctx.query.get("path", ""))
    with ctx.tx() as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"), "project.edit", allow_archived=False)
        n = t.execute("UPDATE project_files SET deleted_at = now() WHERE project_id = $1 AND path = $2 AND deleted_at IS NULL", p["id"], path)
        if not n:
            raise not_found("File")
        activity(t, p, ctx.user_id, "file.deleted", {"path": path})
    return {"ok": True}


@api("GET", "/api/v1/projects/{project_id}/search")
def search_files(ctx: Ctx):
    q = (ctx.query.get("q") or "").strip()
    if len(q) < 2:
        raise ApiError(422, "query_too_short", "Search needs at least 2 characters")
    with ctx.tx(readonly=True) as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"))
        rows = t.fetch("""SELECT path, content FROM project_files WHERE project_id = $1 AND deleted_at IS NULL
                          AND content IS NOT NULL AND (position(lower($2) in lower(content)) > 0 OR position(lower($2) in lower(path)) > 0)""",
                       p["id"], q)
    hits = []
    for r in rows:
        for i, line in enumerate(r["content"].splitlines(), 1):
            if q.lower() in line.lower():
                hits.append({"path": r["path"], "line": i, "text": line[:300]})
                if len(hits) >= 500:
                    break
    return {"results": hits}


# ----------------------------------------------------------------- versions
def snapshot(t: Tx, project_id: uuid.UUID) -> dict:
    files = t.fetch("""SELECT path, content, storage_key, mime_type, size_bytes, content_hash FROM project_files
                       WHERE project_id = $1 AND deleted_at IS NULL ORDER BY path""", project_id)
    circuits = t.fetch("""SELECT id, name, qsir, content_hash, version FROM circuits WHERE project_id = $1 AND deleted_at IS NULL
                          ORDER BY name""", project_id)
    return {"files": files, "circuits": circuits}


@api("GET", "/api/v1/projects/{project_id}/versions")
def list_versions(ctx: Ctx):
    with ctx.tx(readonly=True) as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"))
        rows = t.fetch("""SELECT v.id, v.version, v.label, v.snapshot_hash, v.created_at, u.display_name AS author,
                                 jsonb_array_length(v.snapshot->'files') AS file_count,
                                 jsonb_array_length(v.snapshot->'circuits') AS circuit_count
                          FROM project_versions v JOIN users u ON u.id = v.created_by WHERE v.project_id = $1
                          ORDER BY v.version DESC""", p["id"])
    return {"versions": rows}


@api("POST", "/api/v1/projects/{project_id}/versions", body=VersionBody, scope="write")
def create_version(ctx: Ctx):
    with ctx.tx() as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"), "project.edit")
        snap = snapshot(t, p["id"])
        h = sha256(json.dumps(snap, sort_keys=True, default=str).encode())
        v = t.fetchval("UPDATE projects SET current_version = current_version + 1 WHERE id = $1 RETURNING current_version", p["id"])
        vid = t.fetchval("""INSERT INTO project_versions (project_id, workspace_id, version, label, snapshot, snapshot_hash, created_by)
                            VALUES ($1,$2,$3,$4,$5,$6,$7) RETURNING id""", p["id"], p["workspace_id"], v,
                         ctx.body.label or f"Version {v}", Json(snap), h, ctx.user_id)
        activity(t, p, ctx.user_id, "version.created", {"version": v, "label": ctx.body.label})
    return {"id": vid, "version": v, "snapshot_hash": h}


@api("POST", "/api/v1/projects/{project_id}/versions/{version}/restore", scope="write")
def restore_version(ctx: Ctx):
    try:
        ver = int(ctx.params["version"])
    except ValueError:
        raise not_found("Version")
    with ctx.tx() as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"), "project.edit", allow_archived=False)
        row = t.fetchone("SELECT * FROM project_versions WHERE project_id = $1 AND version = $2", p["id"], ver)
        if not row:
            raise not_found("Version")
        # Preserve current state first so a restore is itself reversible.
        cur = snapshot(t, p["id"])
        v_safe = t.fetchval("UPDATE projects SET current_version = current_version + 1 WHERE id = $1 RETURNING current_version", p["id"])
        t.execute("""INSERT INTO project_versions (project_id, workspace_id, version, label, snapshot, snapshot_hash, created_by)
                     VALUES ($1,$2,$3,$4,$5,$6,$7)""", p["id"], p["workspace_id"], v_safe, f"Auto-saved before restoring v{ver}",
                  Json(cur), sha256(json.dumps(cur, sort_keys=True, default=str).encode()), ctx.user_id)
        snap = row["snapshot"]
        keep = {f["path"] for f in snap["files"]}
        t.execute("UPDATE project_files SET deleted_at = now() WHERE project_id = $1 AND deleted_at IS NULL AND NOT (path = ANY($2::text[]))",
                  p["id"], list(keep))
        for f in snap["files"]:
            ex = t.fetchone("SELECT id, content_hash FROM project_files WHERE project_id = $1 AND path = $2 AND deleted_at IS NULL", p["id"], f["path"])
            if ex and ex["content_hash"] == f["content_hash"]:
                continue
            if ex:
                t.execute("""UPDATE project_files SET content = $2, storage_key = $3, size_bytes = $4, content_hash = $5,
                             revision = revision + 1, updated_by = $6 WHERE id = $1""",
                          ex["id"], f["content"], f["storage_key"], f["size_bytes"], f["content_hash"], ctx.user_id)
            else:
                t.execute("""INSERT INTO project_files (project_id, workspace_id, path, content, storage_key, mime_type, size_bytes,
                             content_hash, created_by, updated_by) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$9)""",
                          p["id"], p["workspace_id"], f["path"], f["content"], f["storage_key"], f["mime_type"],
                          f["size_bytes"], f["content_hash"], ctx.user_id)
        for c in snap["circuits"]:
            cur_c = t.fetchone("SELECT * FROM circuits WHERE id = $1::uuid AND project_id = $2", c["id"], p["id"])
            if cur_c and cur_c["content_hash"] != c["content_hash"]:
                nv = cur_c["version"] + 1
                t.execute("UPDATE circuits SET qsir = $2, content_hash = $3, version = $4, deleted_at = NULL WHERE id = $1",
                          cur_c["id"], Json(c["qsir"]), c["content_hash"], nv)
                t.execute("""INSERT INTO circuit_versions (circuit_id, workspace_id, version, qsir, content_hash, message, author_id)
                             VALUES ($1,$2,$3,$4,$5,$6,$7)""", cur_c["id"], p["workspace_id"], nv, Json(c["qsir"]),
                          c["content_hash"], f"Restored from project v{ver}", ctx.user_id)
        activity(t, p, ctx.user_id, "version.restored", {"version": ver, "safety_version": v_safe})
        audit(t, ctx, "project.version_restored", target_type="project", target_id=p["id"], workspace_id=p["workspace_id"],
              details={"version": ver})
    return {"ok": True, "restored": ver, "safety_version": v_safe}


# ------------------------------------------------------------------ sharing
@api("POST", "/api/v1/projects/{project_id}/members", body=ShareBody)
def share_project(ctx: Ctx):
    with ctx.tx() as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"), "project.share")
        if ROLE_RANK[ctx.body.role] > ROLE_RANK[p["my_role"]]:
            raise forbidden("You cannot grant a role above your own")
        u = t.fetchone("SELECT id, display_name, status FROM users WHERE lower(email) = lower($1)", ctx.body.email.strip())
        if not u or u["status"] != "active":
            raise ApiError(404, "user_not_found", "No active Q-Studio account uses that email. Invite them to the workspace instead.")
        if not t.fetchval("""SELECT 1 FROM organisation_members a JOIN organisation_members b ON a.organisation_id = b.organisation_id
                             WHERE a.user_id = $1 AND b.user_id = $2""", ctx.user_id, u["id"]):
            raise ApiError(409, "external_share", "Project sharing is limited to members of your organisations. "
                                                  "Invite the person to the workspace first.")
        t.execute("""INSERT INTO project_members (project_id, workspace_id, user_id, role_id, added_by, expires_at)
                     VALUES ($1,$2,$3,$4,$5, CASE WHEN $6::int IS NULL THEN NULL ELSE now() + make_interval(days => $6::int) END)
                     ON CONFLICT (project_id, user_id) DO UPDATE SET role_id = EXCLUDED.role_id, expires_at = EXCLUDED.expires_at""",
                  p["id"], p["workspace_id"], u["id"], ctx.body.role, ctx.user_id, ctx.body.expires_in_days)
        notify(t, u["id"], "project_shared", f"{ctx.user['display_name']} shared “{p['name']}” with you",
               f"Role: {ctx.body.role}", f"/app/projects/{p['id']}", p["workspace_id"])
        activity(t, p, ctx.user_id, "project.shared", {"user": str(u["id"]), "role": ctx.body.role})
        audit(t, ctx, "project.shared", target_type="project", target_id=p["id"], workspace_id=p["workspace_id"],
              details={"user": str(u["id"]), "role": ctx.body.role, "expires_in_days": ctx.body.expires_in_days})
    return {"ok": True}


@api("DELETE", "/api/v1/projects/{project_id}/members/{user_id}")
def unshare_project(ctx: Ctx):
    uid = ctx.uuid_param("user_id")
    with ctx.tx() as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"), "project.share" if uid != ctx.user_id else "project.read")
        t.execute("DELETE FROM project_members WHERE project_id = $1 AND user_id = $2", p["id"], uid)
        audit(t, ctx, "project.unshared", target_type="project", target_id=p["id"], workspace_id=p["workspace_id"],
              details={"user": str(uid)})
    return {"ok": True}


# ---------------------------------------------------------- comments/activity
@api("GET", "/api/v1/projects/{project_id}/comments")
def list_comments(ctx: Ctx):
    with ctx.tx(readonly=True) as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"))
        rows = t.fetch("""SELECT c.*, u.display_name AS author_name FROM comments c JOIN users u ON u.id = c.author_id
                          WHERE c.project_id = $1 AND c.deleted_at IS NULL ORDER BY c.created_at""", p["id"])
    return {"comments": rows}


@api("POST", "/api/v1/projects/{project_id}/comments", body=CommentBody)
def add_comment(ctx: Ctx):
    b: CommentBody = ctx.body
    with ctx.tx() as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"), "project.read")
        cid = t.fetchval("""INSERT INTO comments (project_id, workspace_id, target_type, target_id, anchor, body, parent_id, author_id)
                            VALUES ($1,$2,$3,$4::uuid,$5,$6,$7::uuid,$8) RETURNING id""",
                         p["id"], p["workspace_id"], b.target_type, b.target_id, Json(b.anchor), b.body, b.parent_id, ctx.user_id)
        activity(t, p, ctx.user_id, "comment.added", {"target_type": b.target_type})
        for m in re.findall(r"@([\w.+-]+@[\w.-]+)", b.body):
            u = t.fetchone("SELECT id FROM users WHERE lower(email) = lower($1)", m)
            if u and u["id"] != ctx.user_id:
                try:
                    notify(t, u["id"], "mention", f"{ctx.user['display_name']} mentioned you in {p['name']}", b.body[:200],
                           f"/app/projects/{p['id']}", p["workspace_id"])
                except Exception:
                    pass
    return {"id": cid}


@api("DELETE", "/api/v1/projects/{project_id}/comments/{comment_id}")
def delete_comment(ctx: Ctx):
    with ctx.tx() as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"))
        c = t.fetchone("SELECT author_id FROM comments WHERE id = $1 AND project_id = $2", ctx.uuid_param("comment_id"), p["id"])
        if not c:
            raise not_found("Comment")
        if c["author_id"] != ctx.user_id and p["my_role"] not in ("owner", "admin"):
            raise forbidden()
        t.execute("UPDATE comments SET deleted_at = now() WHERE id = $1", ctx.uuid_param("comment_id"))
    return {"ok": True}


@api("GET", "/api/v1/projects/{project_id}/activity")
def project_activity(ctx: Ctx):
    with ctx.tx(readonly=True) as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"))
        rows = t.fetch("""SELECT a.*, u.display_name AS actor_name FROM project_activity a LEFT JOIN users u ON u.id = a.actor_id
                          WHERE a.project_id = $1 ORDER BY a.ts DESC LIMIT $2""", p["id"], ctx.q_int("limit", 100, hi=500))
    return {"activity": rows}


_ = hashlib
