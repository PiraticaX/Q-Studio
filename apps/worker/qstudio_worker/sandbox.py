"""Process sandbox for job execution.

Isolation layers applied to every job (see SECURITY.md → "Execution sandbox"):

1. Separate process and process group, started with ``python -I`` (isolated mode:
   ignores PYTHON* env vars and the user site directory).
2. Scrubbed environment: no database URL, secret key, cloud credentials or tokens.
3. Fresh empty working directory per job, deleted afterwards.
4. ``setrlimit``: CPU seconds, address space (memory), max file size, open files,
   core dumps disabled.
5. Wall-clock timeout, output cap and cooperative cancellation (SIGKILL to the group).
6. Privilege drop to an unprivileged uid/gid when the worker runs as root
   (container default), so the child cannot read the worker's /proc/<pid>/environ.
7. For native user code, a Python audit hook denies sockets, subprocesses and
   writes outside the job directory (defence in depth only).

Remaining limitations are documented in SECURITY.md: a process sandbox is not a
VM boundary; production deployments with untrusted public users should run
native execution on a dedicated executor service with no network egress
(e.g. Fargate task in an isolated subnet, or gVisor/Firecracker).
"""
from __future__ import annotations

import json
import os
if os.name != "nt":
    import resource
import selectors
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

_ROOT = Path(__file__).resolve().parents[3]
_PYTHONPATH = os.pathsep.join(str(_ROOT / p) for p in ("packages/quantum-core", "apps/worker"))
SANDBOX_UID = int(os.environ.get("QSTUDIO_SANDBOX_UID", "65534"))
SANDBOX_GID = int(os.environ.get("QSTUDIO_SANDBOX_GID", "65534"))


def _set_limit(kind: int, soft: int, hard: int | None = None) -> tuple[int, int]:
    """Set a limit without trying to raise a parent-imposed hard limit.

    Desktop launches can impose a finite hard ``RLIMIT_AS`` (macOS commonly does
    this).  A child may reduce that limit but cannot raise it, so blindly asking
    for the configured memory limit makes ``Popen(..., preexec_fn=...)`` fail
    before the sandbox starts.  Clamp both requested values to the inherited
    hard limit and return the effective values for diagnostics.
    """
    _current_soft, inherited_hard = resource.getrlimit(kind)
    requested_hard = soft if hard is None else hard
    if inherited_hard != resource.RLIM_INFINITY:
        soft = min(soft, inherited_hard)
        requested_hard = min(requested_hard, inherited_hard)
    # A soft limit must never exceed the hard limit, including when the caller
    # passed a lower explicit hard limit.
    soft = min(soft, requested_hard)
    resource.setrlimit(kind, (soft, requested_hard))
    return soft, requested_hard


@dataclass
class SandboxLimits:
    cpu_seconds: int = 60
    memory_mb: int = 2048
    wall_seconds: int = 60
    max_output_bytes: int = 2 * 1024 * 1024
    max_file_mb: int = 64
    max_open_files: int = 256


@dataclass
class SandboxResult:
    outcome: str  # completed | timeout | cancelled | killed | error
    exit_code: int | None
    result: dict | None
    message: str | None
    wall_ms: float
    cpu_seconds: float
    max_rss_kb: int
    isolation: dict


def _preexec(limits: SandboxLimits, drop: bool):
    def fn():
        os.setsid()
        _set_limit(resource.RLIMIT_CPU, limits.cpu_seconds, limits.cpu_seconds + 1)
        mem = limits.memory_mb * 1024 * 1024
        try:
            _set_limit(resource.RLIMIT_AS, mem)
        except (OSError, ValueError):
            # Darwin exposes RLIMIT_AS but rejects changes to it on some host
            # configurations.  Refusing to start every job is worse than the
            # documented best-effort memory guard; Linux worker images still
            # enforce the hard address-space limit.
            if sys.platform != "darwin":
                raise
        _set_limit(resource.RLIMIT_FSIZE, limits.max_file_mb * 1024 * 1024)
        _set_limit(resource.RLIMIT_NOFILE, limits.max_open_files)
        _set_limit(resource.RLIMIT_CORE, 0)
        if drop:
            os.setgroups([])
            os.setgid(SANDBOX_GID)
            os.setuid(SANDBOX_UID)
    return fn


def run_sandboxed(spec: dict, limits: SandboxLimits, on_line: Callable[[str, str], None],
                  should_cancel: Callable[[], bool]) -> SandboxResult:
    if os.name == "nt":
        from .windows_runner import run_validated
        return run_validated(spec, limits, on_line, should_cancel, _PYTHONPATH)
    workdir = Path(tempfile.mkdtemp(prefix="qstudio-job-"))
    drop = os.geteuid() == 0
    if drop:
        os.chown(workdir, SANDBOX_UID, SANDBOX_GID)
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(workdir), "TMPDIR": str(workdir), "LANG": "C.UTF-8",
           "PYTHONPATH": _PYTHONPATH, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUNBUFFERED": "1", "MPLBACKEND": "Agg",
           "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}
    # -I ignores PYTHON* variables, including PYTHONDONTWRITEBYTECODE.
    # -B must be explicit so imports never mutate a signed application bundle.
    # The module search path is injected explicitly via the bootstrap.
    boot = ("import sys; sys.path[:0] = %r; from qstudio_worker.runner import main; "
            "import io; sys.stdout = io.TextIOWrapper(sys.stdout.buffer, line_buffering=True); raise SystemExit(main())"
            % _PYTHONPATH.split(os.pathsep))
    t0 = time.perf_counter()
    proc = subprocess.Popen([sys.executable, "-I", "-B", "-c", boot], cwd=workdir, env=env, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, preexec_fn=_preexec(limits, drop), close_fds=True)
    assert proc.stdin and proc.stdout and proc.stderr
    try:
        proc.stdin.write(json.dumps(spec).encode())
        proc.stdin.close()
    except BrokenPipeError:
        pass
    sel = selectors.DefaultSelector()
    sel.register(proc.stdout, selectors.EVENT_READ, "stdout")
    sel.register(proc.stderr, selectors.EVENT_READ, "stderr")
    partial = {"stdout": b"", "stderr": b""}
    total = 0
    outcome, message = "completed", None
    last_check = 0.0
    open_streams = 2
    while open_streams:
        for key, _ in sel.select(timeout=0.25):
            chunk = os.read(key.fileobj.fileno(), 65536)
            if not chunk:
                sel.unregister(key.fileobj)
                open_streams -= 1
                continue
            total += len(chunk)
            if total > limits.max_output_bytes:
                outcome, message = "killed", f"Output exceeded {limits.max_output_bytes // 1024} KB"
                _kill(proc)
                break
            data = partial[key.data] + chunk
            *lines, partial[key.data] = data.split(b"\n")
            for ln in lines:
                on_line(key.data, ln.decode("utf-8", "replace"))
        elapsed = time.perf_counter() - t0
        if outcome == "completed" and elapsed > limits.wall_seconds:
            outcome, message = "timeout", f"Wall-clock limit of {limits.wall_seconds}s exceeded"
            _kill(proc)
        if outcome == "completed" and time.time() - last_check > 0.5:
            last_check = time.time()
            if should_cancel():
                outcome, message = "cancelled", "Cancelled"
                _kill(proc)
    for k, v in partial.items():
        if v:
            on_line(k, v.decode("utf-8", "replace"))
    _, status, ru = os.wait4(proc.pid, 0)
    proc.returncode = os.waitstatus_to_exitcode(status)
    wall_ms = (time.perf_counter() - t0) * 1000
    result = None
    rf = workdir / "result.json"
    if outcome == "completed":
        if proc.returncode is not None and proc.returncode < 0:
            sig = -proc.returncode
            outcome = "killed"
            message = {signal.SIGXCPU: "CPU time limit exceeded", signal.SIGKILL: "Process killed (memory or CPU limit)",
                       signal.SIGSEGV: "Process crashed (segmentation fault)"}.get(sig, f"Terminated by signal {sig}")
        elif rf.exists():
            try:
                result = json.loads(rf.read_text())
            except json.JSONDecodeError:
                message = "Sandbox produced an unreadable result"
        else:
            outcome, message = "killed", "Sandbox exited without a result (memory limit or fatal error)"
            if proc.returncode == 1:
                message = "Sandbox failed to start or ran out of memory"
    shutil.rmtree(workdir, ignore_errors=True)
    iso = {"process_group": True, "rlimits": {"cpu_s": limits.cpu_seconds, "memory_mb": limits.memory_mb,
                                              "file_mb": limits.max_file_mb, "nofile": limits.max_open_files},
           "uid_drop": drop, "scrubbed_env": True, "python_isolated_mode": True,
           "memory_limit": "best_effort_macos" if sys.platform == "darwin" else "rlimit_as",
           "audit_hook": spec.get("kind") == "native", "network_isolation": "infrastructure (security groups)"}
    return SandboxResult(outcome, proc.returncode, result, message, wall_ms, ru.ru_utime + ru.ru_stime, ru.ru_maxrss, iso)


def _kill(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        try:
            proc.kill()
        except ProcessLookupError:
            pass
