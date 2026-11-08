"""Sandbox entry point. Executed as a separate, resource-limited process by the worker.

    python -I -m qstudio_worker.runner < spec.json      (cwd = an empty per-job directory)

Reads the job spec from stdin, writes progress lines to stdout and the final
result document to ``result.json`` in the working directory.  It never receives
database URLs, cloud credentials or other users' data.
"""
from __future__ import annotations

import io
import json
import os
import sys
import time
import traceback


def _deny_hook(allow_write_root: str):
    """Audit hook: defence-in-depth for native user code (NOT a security boundary on its own)."""
    blocked = {"socket.connect", "socket.bind", "socket.sendto", "socket.getaddrinfo", "subprocess.Popen", "os.system",
               "os.exec", "os.posix_spawn", "os.fork", "os.forkpty", "os.spawn", "os.kill", "os.killpg", "ctypes.dlopen",
               "pty.spawn", "sys.addaudithook", "os.chdir", "os.symlink", "os.link", "shutil.rmtree"}

    def hook(event, args):
        if event in blocked or event.startswith("socket.") and event not in ("socket.__new__",):
            raise PermissionError(f"Operation '{event}' is not permitted in the Q-Studio sandbox")
        if event == "open" and args and isinstance(args[0], (str, bytes)):
            path = os.fsdecode(args[0])
            mode = args[1] if len(args) > 1 and isinstance(args[1], str) else "r"
            if any(m in str(mode) for m in "wax+"):
                full = os.path.realpath(path)
                if not full.startswith(allow_write_root):
                    raise PermissionError(f"Writing outside the job directory is not permitted ({path})")
    return hook


def main() -> int:
    spec = json.loads(sys.stdin.read())
    out_path = os.path.join(os.getcwd(), "result.json")
    t0 = time.perf_counter()
    kind = spec.get("kind")
    try:
        if kind == "native":
            result = _native(spec)
        elif kind == "algorithm" and spec.get("algorithm_variational"):
            from qstudio_quantum.algorithms import LIBRARY
            from qstudio_quantum.execute import environment_manifest
            a = LIBRARY[spec["algorithm_id"]]
            print(f"[qstudio] running variational workflow '{a.name}'", flush=True)
            var = a.variational(spec.get("algorithm_params") or {})
            for h in var.get("history", [])[-5:]:
                print(f"[qstudio] {json.dumps(h)}", flush=True)
            result = {"ok": True, "variational": var, "circuit": var.get("circuit"), "environment": environment_manifest()}
        else:
            from qstudio_quantum.execute import execute
            print(f"[qstudio] simulating with method={spec.get('method')} shots={spec.get('shots')}", flush=True)
            result = execute(spec)
            if result.get("ok") and kind == "algorithm":
                from qstudio_quantum.algorithms import LIBRARY
                a = LIBRARY[spec["algorithm_id"]]
                if a.analyse:
                    result["analysis"] = a.analyse(result["result"], spec.get("algorithm_params") or {})
            if result.get("ok"):
                r = result["result"]
                print(f"[qstudio] completed: {r['num_qubits']} qubits, depth {r['metrics']['depth']}, "
                      f"{r['runtime_ms']:.1f} ms", flush=True)
                if r.get("counts"):
                    top = sorted(r["counts"].items(), key=lambda kv: -kv[1])[:8]
                    print("[qstudio] top outcomes: " + ", ".join(f"{k}:{v}" for k, v in top), flush=True)
            else:
                print(f"[qstudio] {result.get('error')}", file=sys.stderr, flush=True)
    except Exception as exc:  # report, do not crash silently
        tb = traceback.format_exc(limit=6)
        print(tb, file=sys.stderr, flush=True)
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}", "error_code": "execution_error"}
    result["sandbox_runtime_ms"] = round((time.perf_counter() - t0) * 1000, 3)
    with open(out_path, "w") as f:
        json.dump(result, f)
    return 0 if result.get("ok") else 3


def _native(spec: dict) -> dict:
    """Execute arbitrary user Python. stdout/stderr are streamed to the worker."""
    from qstudio_quantum.execute import environment_manifest
    env = environment_manifest()
    fw = spec.get("framework")
    needed = {"qiskit": "qiskit", "pennylane": "pennylane", "cirq": "cirq"}.get(fw or "")
    src = spec.get("source") or ""
    for mod in ("qiskit", "pennylane", "cirq"):
        if (f"import {mod}" in src or f"from {mod}" in src) and env["frameworks"].get(mod) is None:
            return {"ok": False, "error_code": "sdk_not_installed",
                    "error": f"{mod} is not installed in this worker image, so the program cannot run natively. "
                             f"Use 'Run' (static extraction on the Q-Studio simulator) or deploy a worker image with "
                             f"the {mod} SDK (see apps/worker/requirements-frameworks.txt).", "environment": env}
    _ = needed
    root = os.path.realpath(os.getcwd())
    code = compile(src, spec.get("source_path") or "<main>", "exec")
    # Pre-import heavy SDKs before the audit hook is installed (their import machinery may use ctypes).
    import importlib
    for mod in ("numpy", "scipy", "qiskit", "qiskit_aer", "pennylane", "cirq", "matplotlib"):
        if mod in src or mod == "numpy":
            try:
                if mod == "matplotlib":
                    import matplotlib
                    matplotlib.use("Agg")
                importlib.import_module(mod)
            except ImportError:
                pass
    sys.addaudithook(_deny_hook(root))
    g = {"__name__": "__main__", "__file__": spec.get("source_path") or "main.py"}
    exec(code, g)  # noqa: S102 - this is the sandbox
    sys.stdout.flush()
    return {"ok": True, "native": True, "environment": env,
            "note": "Native execution output is shown in the log. Q-Studio does not infer circuits or states from "
                    "arbitrary native programs."}


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, line_buffering=True)
    raise SystemExit(main())
