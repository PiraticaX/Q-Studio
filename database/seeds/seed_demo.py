"""Demo data seeder — DEVELOPMENT ONLY.

Creates a demo account and a few projects *through the public API* (so every row is produced by
the real code paths and every result comes from real simulator runs — nothing is inserted by
hand and no statistics are fabricated).

    export QSTUDIO_DEMO_PASSWORD='<choose a password>'      # never commit it
    python database/seeds/seed_demo.py --base http://127.0.0.1:8000

Requires the API to run with QSTUDIO_EMAIL_BACKEND=console (non-production) so the
verification e-mail can be read from the development outbox. Refuses to run otherwise.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import time

import requests

DEMO_EMAIL = "demo@example.com"
ALGORITHMS = [("bell", {}), ("ghz", {"n": 4}), ("grover", {}), ("qft", {})]


class Api:
    def __init__(self, base: str):
        self.base, self.s, self.csrf = base.rstrip("/"), requests.Session(), None

    def call(self, method: str, path: str, ok=(200, 201), **kw):
        h = {"X-CSRF-Token": self.csrf} if self.csrf and method != "GET" else {}
        r = self.s.request(method, f"{self.base}/api/v1{path}", headers=h, timeout=60, **kw)
        if r.status_code not in ok:
            raise SystemExit(f"{method} {path} → {r.status_code}: {r.text[:300]}")
        return r.json()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=os.environ.get("QSTUDIO_API_URL", "http://127.0.0.1:8000"))
    args = ap.parse_args()
    pw = os.environ.get("QSTUDIO_DEMO_PASSWORD")
    if not pw:
        print("Set QSTUDIO_DEMO_PASSWORD (min 12 chars, mixed character classes).", file=sys.stderr)
        return 2
    api = Api(args.base)
    probe = api.s.get(f"{api.base}/api/v1/dev/outbox", params={"to": DEMO_EMAIL}, timeout=10)
    if probe.status_code != 200:
        print("Development outbox unavailable — refusing to seed a non-development deployment.", file=sys.stderr)
        return 3

    r = api.s.post(f"{api.base}/api/v1/auth/login", json={"email": DEMO_EMAIL, "password": pw}, timeout=30)
    if r.status_code == 200:
        api.csrf = r.json()["csrf_token"]
        print(f"signed in as existing {DEMO_EMAIL}")
    else:
        reg = api.call("POST", "/auth/register", json={"email": DEMO_EMAIL, "password": pw,
                                                         "display_name": "Demo User", "accept_terms": True})
        api.csrf = reg["csrf_token"]
        msgs = api.s.get(f"{api.base}/api/v1/dev/outbox", params={"to": DEMO_EMAIL}, timeout=10).json()["messages"]
        token = re.search(r"token=([\w-]+)", msgs[-1]["action_url"]).group(1)
        api.call("POST", "/auth/verify-email", json={"token": token})
        print(f"registered and verified {DEMO_EMAIL}")

    sess = api.call("GET", "/auth/session")
    ws = sess["workspaces"][0]["id"]
    existing = {p["name"] for p in api.call("GET", "/projects")["projects"]}
    for algo, params in ALGORITHMS:
        name = f"Demo — {algo.upper()}"
        if name in existing:
            print(f"skip {name} (exists)")
            continue
        made = api.call("POST", f"/algorithms/{algo}/clone", json={"workspace_id": ws, "params": params, "name": name})
        job = api.call("POST", f"/projects/{made['project_id']}/jobs",
                       json={"kind": "circuit", "circuit_id": made["circuit_id"], "shots": 2048,
                             "experiment_name": f"{algo} baseline"})["job"]
        for _ in range(300):
            st = api.call("GET", f"/jobs/{job['id']}")["job"]["status"]
            if st in ("succeeded", "failed", "cancelled", "timed_out"):
                break
            time.sleep(0.2)
        print(f"created {name}: job {job['id'][:8]} {st}")
    print("demo seed complete (requires a running worker for jobs to finish)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
