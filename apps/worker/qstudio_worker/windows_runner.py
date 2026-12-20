"""Windows subprocess path for validated simulations; arbitrary Python is disabled."""
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from .sandbox import SandboxResult


def run_validated(spec, limits, on_line, should_cancel, pythonpath):
    isolation = {"native_python": False, "scrubbed_env": True,
                 "python_isolated_mode": True, "memory_limit": "unavailable"}
    if spec.get("kind") == "native":
        return SandboxResult("error", None, None, "Native Python is disabled on Windows", 0, 0, 0, isolation)
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="qstudio-job-") as work:
        env = {name: os.environ[name] for name in ("SYSTEMROOT", "WINDIR") if name in os.environ}
        env.update(TEMP=work, TMP=work, USERPROFILE=work, MPLCONFIGDIR=work,
                   OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
        boot = f"import sys; sys.path[:0]={pythonpath.split(os.pathsep)!r}; from qstudio_worker.runner import main; sys.exit(main())"
        events = queue.Queue(maxsize=32)
        with subprocess.Popen([sys.executable, "-I", "-B", "-u", "-c", boot], env=env, cwd=work,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW) as proc:
            def drain():
                for block in iter(lambda: proc.stdout.read1(65536), b""):
                    events.put(block)
                events.put(None)

            threading.Thread(target=drain, daemon=True).start()
            outcome, message, total, pending = "completed", None, 0, b""
            try:
                proc.stdin.write(json.dumps(spec).encode())
                proc.stdin.close()
                while True:
                    if time.monotonic() - started > limits.wall_seconds:
                        outcome, message = "timeout", "Wall-clock limit exceeded"
                        break
                    if should_cancel():
                        outcome, message = "cancelled", "Cancelled"
                        break
                    try:
                        block = events.get(timeout=0.2)
                    except queue.Empty:
                        continue
                    if block is None:
                        proc.wait(timeout=2)
                        break
                    total += len(block)
                    if total > limits.max_output_bytes:
                        outcome, message = "killed", "Output limit exceeded"
                        break
                    *lines, pending = (pending + block).split(b"\n")
                    for line in lines:
                        on_line("stdout", line.decode("utf-8", "replace"))
            finally:
                if proc.poll() is None:
                    proc.kill()
                proc.wait()
            result = None
            if outcome == "completed":
                try:
                    result = json.loads((Path(work) / "result.json").read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    outcome, message = "error", "Worker exited without a readable result"
            return SandboxResult(outcome, proc.returncode, result, message,
                                 (time.monotonic() - started) * 1000, 0, 0, isolation)
