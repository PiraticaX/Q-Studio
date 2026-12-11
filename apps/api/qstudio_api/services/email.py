"""Transactional email (verification, password reset, invitations, job alerts).

Backends:
* ``console`` (development): writes each message as JSON into ``var/outbox`` and
  logs it.  The dev-only endpoint ``GET /api/v1/dev/outbox`` exposes the
  outbox so local end-to-end tests can complete email verification.
* ``smtp``: any SMTP relay, including Amazon SES SMTP endpoints (STARTTLS).
"""
from __future__ import annotations

import json
import logging
import smtplib
import ssl
import time
import uuid
from email.message import EmailMessage
from html import escape

from ..config import Settings

log = logging.getLogger("qstudio.email")


class EmailDeliveryError(RuntimeError):
    """Raised when the configured transactional email provider rejects a message."""


def _html(title: str, body: str, action_label: str | None, action_url: str | None, public_url: str) -> str:
    button = (f'<p style="margin:24px 0"><a href="{escape(action_url)}" style="background:#FF6B35;color:#101010;'
              f'padding:10px 18px;border-radius:6px;text-decoration:none;font-weight:600">{escape(action_label)}</a></p>'
              f'<p style="color:#666;font-size:12px">Or paste this link: {escape(action_url)}</p>') if action_url else ""
    return (f'<div style="font-family:Inter,Arial,sans-serif;background:#EEEEEA;padding:32px">'
            f'<div style="max-width:560px;margin:auto;background:#fff;border:1px solid #D5D5D0;border-radius:8px;padding:32px">'
            f'<img src="{escape(public_url)}/brand/qiris-mark-64.png" width="40" height="40" alt="QIRIS" />'
            f'<h1 style="font-size:20px;color:#171717">{escape(title)}</h1>'
            f'<p style="color:#171717;font-size:14px;line-height:1.6">{escape(body)}</p>{button}'
            f'<p style="color:#858585;font-size:11px;margin-top:32px">QIRIS Private Limited Powered by Aion-IA : A Quantum Research Company</p>'
            f'</div></div>')


def send(settings: Settings, to: str, subject: str, body: str, action_label: str | None = None,
         action_url: str | None = None, kind: str = "generic") -> None:
    text = body + (f"\n\n{action_label}: {action_url}\n" if action_url else "\n")
    html = _html(subject, body, action_label, action_url, settings.public_url)
    if settings.email_backend == "smtp":
        msg = EmailMessage()
        msg["From"] = settings.email_from
        msg["To"] = to
        msg["Subject"] = subject
        msg.set_content(text)
        msg.add_alternative(html, subtype="html")
        try:
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as s:
                s.starttls(context=ssl.create_default_context())
                if settings.smtp_user:
                    s.login(settings.smtp_user, settings.smtp_password)
                s.send_message(msg)
        except (OSError, smtplib.SMTPException) as exc:
            # Never leak provider credentials or raw SMTP responses to clients.
            log.exception("email delivery failed kind=%s host=%s", kind, settings.smtp_host)
            raise EmailDeliveryError("Transactional email delivery failed") from exc
        log.info("email sent kind=%s to=%s", kind, to)
        return
    settings.outbox_dir.mkdir(parents=True, exist_ok=True)
    rec = {"id": uuid.uuid4().hex, "ts": time.time(), "kind": kind, "to": to, "subject": subject, "text": text,
           "action_url": action_url}
    (settings.outbox_dir / f"{int(time.time() * 1000)}-{rec['id'][:8]}.json").write_text(json.dumps(rec, indent=2))
    log.info("email (console backend) kind=%s to=%s action=%s", kind, to, action_url)


def read_outbox(settings: Settings, to: str | None = None, limit: int = 20) -> list[dict]:
    if not settings.outbox_dir.exists():
        return []
    files = sorted(settings.outbox_dir.glob("*.json"), reverse=True)
    out = []
    for f in files:
        rec = json.loads(f.read_text())
        if to and rec["to"].lower() != to.lower():
            continue
        out.append(rec)
        if len(out) >= limit:
            break
    return out
