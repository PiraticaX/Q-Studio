"""Exercise the local runtime on a fresh profile with no external requests."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

REPO = Path(os.environ.get("QSTUDIO_SMOKE_REPO", Path(__file__).resolve().parents[2])).resolve()


@contextmanager
def smoke_profile():
    if os.name == "nt":
        # Inherit the user-only Windows Temp ACL, just as Electron inherits the
        # Windows AppData ACL. Python 3.13's 0700 ACL can deny a restricted token.
        parent = Path(tempfile.gettempdir())
        path = parent / f"Q-Studio smoke ü {secrets.token_hex(12)}"
        path.mkdir()
        try:
            yield path
        finally:
            shutil.rmtree(path)
    else:
        with tempfile.TemporaryDirectory(prefix="Q-Studio smoke ü ") as path:
            yield path


def exercise(python, _legacy_runtime=None):
    env = {k: v for k, v in os.environ.items() if k in
           {"PATH", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR"}}
    env["PYTHONPATH"] = os.pathsep.join(str(REPO / p) for p in ("apps/api", "apps/worker", "packages/quantum-core"))
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    with smoke_profile() as profile:
        job = None
        for restart in range(2):
            secret = secrets.token_hex(32)
            with subprocess.Popen([python, "-m", "qstudio_api.desktop", profile],
                                  cwd=REPO, env=env, text=True, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE) as process:
                try:
                    process.stdin.write(json.dumps({"token": secret}) + "\n")
                    process.stdin.flush()
                    for line in process.stdout:
                        if line.startswith('{"origin"'):
                            base = json.loads(line)["origin"]
                            break
                    else:
                        raise RuntimeError("Desktop runtime did not start")
                    csrf = ""

                    def req(route, body=None, *, expected=200, authorize=True, origin=None, raw=False):
                        headers = {"X-QStudio-Desktop": secret} if authorize else {}
                        if origin:
                            headers["Origin"] = origin
                        if body is not None:
                            headers.update({"Content-Type": "application/json", "X-CSRF-Token": csrf})
                        request = urllib.request.Request(base + route, headers=headers,
                                                         data=None if body is None else json.dumps(body).encode())
                        try:
                            response = urllib.request.urlopen(request, timeout=15)
                        except urllib.error.HTTPError as error:
                            response = error
                        with response:
                            data = response.read()
                            assert response.code == expected, (route, response.code, data[:500])
                            return data if raw else json.loads(data or b"null")

                    for attempt in range(60):
                        try:
                            session = req("/api/v1/auth/session")
                            break
                        except urllib.error.URLError:
                            time.sleep(0.3)
                    else:
                        raise RuntimeError("API not ready")
                    csrf = session["csrf_token"]
                    dashboard = req(f"/api/v1/dashboard?workspace_id={session['workspaces'][0]['id']}")
                    assert isinstance(dashboard.get("totals"), dict), dashboard
                    assert dashboard["totals"].get("projects", 0) >= 0, dashboard
                    req("/api/v1/auth/session", expected=403, authorize=False)
                    req("/api/v1/auth/session", expected=403, origin="https://example.invalid")
                    req("/api/v1/auth/register", {}, expected=404)
                    req("/app", raw=True)
                    if not restart:
                        pid = req("/api/v1/projects", {"workspace_id": session["workspaces"][0]["id"],
                                                       "name": "Offline smoke test"}, expected=200)["project"]["id"]
                        listed = req(f"/api/v1/projects?workspace_id={session['workspaces'][0]['id']}")
                        assert any(project["id"] == pid for project in listed["projects"])
                        assert all(isinstance(project.get("tags"), list) for project in listed["projects"])
                        dashboard = req(f"/api/v1/dashboard?workspace_id={session['workspaces'][0]['id']}")
                        assert dashboard["totals"]["projects"] >= 1, dashboard
                        route = f"/api/v1/projects/{pid}/jobs"
                        req(route, {"kind": "native", "source": "pass", "shots": 8}, expected=422)
                        job = req(route, {"kind": "algorithm", "algorithm_id": "bell",
                                          "shots": 128, "seed": 27})["job"]["id"]
                        for _ in range(90):
                            record = req(f"/api/v1/jobs/{job}")["job"]
                            if record["status"] == "succeeded":
                                break
                            assert record["status"] not in {"failed", "cancelled", "timed_out"}, record
                            time.sleep(0.4)
                        else:
                            raise RuntimeError("Simulation did not complete")
                    result = req(f"/api/v1/jobs/{job}/result")
                    payload = result["result"]
                    counts = payload.get("counts") or payload.get("simulation", {}).get("counts") or payload.get("result", {}).get("counts")
                    assert counts or '"counts"' in json.dumps(payload), list(payload)
                    assert req(f"/api/v1/jobs/{job}/export?format=json", raw=True)
                    print(f"Smoke phase {restart + 1} passed", flush=True)
                finally:
                    process.stdin.close()
                    process.wait(timeout=110)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("usage: smoke.py PATH_TO_PYTHON")
    exercise(sys.argv[1])
