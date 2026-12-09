"""Generate API_REFERENCE.md from the registered routes and their Pydantic request models.

    PYTHONPATH=packages/quantum-core:apps/api python3 scripts/gen_api_reference.py > API_REFERENCE.md
"""
from __future__ import annotations

import json
import os

os.environ.setdefault("QSTUDIO_SECRET_KEY", "ZG9jcy1nZW5lcmF0aW9uLW9ubHktbm90LWEtc2VjcmV0LTAwMDA=")
os.environ.setdefault("DATABASE_URL", "postgresql://docs@127.0.0.1:1/none")

from qstudio_api import app as _app  # noqa: E402,F401  (imports every route module)
from qstudio_api.http import ROUTE_META  # noqa: E402

SECTION = {"auth": "Authentication", "account": "Account", "tenancy": "Organisations & workspaces",
           "projects": "Projects & files", "circuits": "Circuits & conversion", "jobs": "Jobs, results & experiments",
           "studio": "Studio (plots, datasets, algorithms, dashboard, health)", "platform": "Providers, billing, import/export, Copilot"}
AUTH = {"user": "session or API key", "optional": "optional", "none": "public"}


def schema_table(model) -> list[str]:
    sch = model.model_json_schema()
    defs = sch.get("$defs", {})
    req = set(sch.get("required", []))
    rows = ["| Field | Type | Required | Constraints / default |", "|---|---|---|---|"]
    for name, f in sch.get("properties", {}).items():
        if "$ref" in f:
            f = defs.get(f["$ref"].split("/")[-1], f)
        t = f.get("type") or " \\| ".join(x.get("type", "") for x in f.get("anyOf", []) if x.get("type")) or "object"
        if "enum" in f:
            t = " \\| ".join(f'`{e}`' for e in f["enum"])
        elif any("enum" in x for x in f.get("anyOf", [])):
            t = " \\| ".join(f'`{e}`' for x in f["anyOf"] for e in x.get("enum", [])) + " \\| null"
        cons = []
        for k in ("minLength", "maxLength", "minimum", "maximum", "maxItems"):
            if k in f:
                cons.append(f"{k}={f[k]}")
        if "default" in f:
            cons.append(f"default `{json.dumps(f['default'])}`")
        rows.append(f"| `{name}` | {t} | {'yes' if name in req else ''} | {', '.join(cons)} |")
    return rows


def main() -> None:
    out = ["# Q-Studio API reference", "",
           "_Generated from the route registry by `scripts/gen_api_reference.py` — do not edit by hand._", "",
           "Base URL: `https://<your-domain>` (local: `http://127.0.0.1:8000`). All endpoints return JSON.", "",
           "## Conventions", "",
           "* **Authentication** — browser sessions use the HttpOnly `qs_session` cookie; automation uses "
           "`Authorization: Bearer qsk_<key>` API keys (scoped: `read`, `write`, `jobs`, or `*`).",
           "* **CSRF** — state-changing requests authenticated by session cookie must send `X-CSRF-Token` equal to the "
           "`csrf_token` returned by login/register/session. API-key requests are exempt.",
           "* **Errors** — `{\"error\": {\"code\", \"message\", \"details\", \"diagnostic_id\"}}`; HTTP 401 unauthenticated, "
           "403 forbidden/csrf/tenant policy, 404 not found (also returned for resources in other tenants), 409 conflict "
           "(e.g. stale file revision), 413 too large, 422 validation, 429 rate limited (with `Retry-After`).",
           "* **Rate limits** — `auth` class endpoints use `QSTUDIO_AUTH_RATE_LIMIT_PER_MINUTE` per IP; others "
           "`QSTUDIO_RATE_LIMIT_PER_MINUTE`.",
           "* Every response carries `X-Request-Id`; quote it (or `diagnostic_id`) when reporting problems.", "",
           "## Worked example (API key)", "",
           "```bash",
           "export QS=https://<your-domain>  QS_KEY=qsk_<created in Settings → API keys>",
           "# 1. convert Qiskit source to QSIR (fidelity label + diagnostics in the response)",
           "curl -sS -H \"Authorization: Bearer $QS_KEY\" -H 'Content-Type: application/json' \\",
           "  -d '{\"source\": \"from qiskit import QuantumCircuit\\nqc = QuantumCircuit(2, 2)\\nqc.h(0)\\nqc.cx(0, 1)\\nqc.measure([0, 1], [0, 1])\"}' \\",
           "  $QS/api/v1/convert/code-to-circuit",
           "# 2. submit a job with that QSIR to the local simulator",
           "curl -sS -H \"Authorization: Bearer $QS_KEY\" -H 'Content-Type: application/json' \\",
           "  -d '{\"kind\": \"circuit\", \"qsir\": <circuit from step 1>, \"shots\": 4096, \"seed\": 7}' \\",
           "  $QS/api/v1/projects/<project-id>/jobs",
           "# 3. poll status, then fetch the result (counts, probabilities, state views when simulated)",
           "curl -sS -H \"Authorization: Bearer $QS_KEY\" $QS/api/v1/jobs/<job-id>",
           "curl -sS -H \"Authorization: Bearer $QS_KEY\" $QS/api/v1/jobs/<job-id>/result",
           "```", "",
           "Job status values: `draft`, `validating`, `queued`, `provisioning`, `compiling`, `submitted`, `running`, `collecting` (active) and `succeeded`, `failed`, `cancelled`, `timed_out`, `unknown` (terminal). "
           "`GET /api/v1/jobs/{id}/events` streams status and log lines as Server-Sent Events.", ""]
    groups: dict[str, list[dict]] = {}
    for m in ROUTE_META:
        groups.setdefault(m["module"].rsplit(".", 1)[-1], []).append(m)
    out += ["## Index", ""] + [f"* [{SECTION.get(g, g)}](#{SECTION.get(g, g).lower().replace(' ', '-').replace('&', '').replace(',', '').replace('(', '').replace(')', '').replace('/', '')}) — {len(v)} endpoints" for g, v in groups.items()] + [""]
    for g, items in groups.items():
        out += [f"## {SECTION.get(g, g)}", ""]
        for m in items:
            out += [f"### `{m['method']} {m['path']}`", ""]
            if m["doc"]:
                out += [m["doc"].splitlines()[0], ""]
            flags = [f"auth: {AUTH[m['auth']]}"]
            if m["auth"] != "none" and m["method"] not in ("GET", "HEAD") and m["csrf"]:
                flags.append("CSRF required for sessions")
            if m["scope"]:
                flags.append(f"API-key scope: `{m['scope']}`")
            if m["rate"] != "default":
                flags.append(f"rate class: `{m['rate']}`")
            if m["allow_unverified"]:
                flags.append("allowed before email verification")
            out += ["* " + " · ".join(flags), ""]
            if m["body"] is not None:
                out += [f"Request body (`{m['body'].__name__}`):", ""] + schema_table(m["body"]) + [""]
    out += [f"_{len(ROUTE_META)} endpoints._", ""]
    print("\n".join(out))


if __name__ == "__main__":
    main()
