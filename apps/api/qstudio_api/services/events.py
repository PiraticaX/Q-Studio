"""Audit log, project activity and in-app notifications."""
from __future__ import annotations

import uuid
from typing import Any

from ..db import Json, Tx


def audit(t: Tx, ctx: Any, action: str, *, target_type: str | None = None, target_id: Any = None,
          workspace_id: Any = None, organisation_id: Any = None, outcome: str = "success",
          details: dict | None = None, actor_id: Any = None) -> None:
    t.execute("""INSERT INTO audit_logs (actor_user_id, organisation_id, workspace_id, action, target_type, target_id,
                                         outcome, ip, user_agent, request_id, details)
                 VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)""",
              actor_id or (ctx.user["id"] if ctx and ctx.user else None), organisation_id, workspace_id, action,
              target_type, str(target_id) if target_id is not None else None, outcome,
              getattr(ctx, "ip", None), getattr(ctx, "user_agent", None), getattr(ctx, "request_id", None),
              Json(details or {}))


def activity(t: Tx, project: dict, actor_id: uuid.UUID, action: str, details: dict | None = None) -> None:
    t.execute("""INSERT INTO project_activity (project_id, workspace_id, actor_id, action, details)
                 VALUES ($1,$2,$3,$4,$5)""", project["id"], project["workspace_id"], actor_id, action, Json(details or {}))


def notify(t: Tx, user_id: uuid.UUID, kind: str, title: str, body: str = "", link: str | None = None,
           workspace_id: Any = None, dedupe_key: str | None = None) -> None:
    # app_notify (SECURITY DEFINER) allows notifying users who share an organisation with the caller.
    t.execute("SELECT app_notify($1,$2,$3,$4,$5,$6,$7)", user_id, workspace_id, kind, title, body, link, dedupe_key)
