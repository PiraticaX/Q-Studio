"""Sandbox unit tests (no database): limits, cancellation, environment scrubbing."""
import os
import resource
import sys
import time

from qstudio_worker.sandbox import SandboxLimits, _set_limit, run_sandboxed


def run(spec, **kw):
    lines = []
    lim = SandboxLimits(**{"cpu_seconds": 10, "memory_mb": 1024, "wall_seconds": 10, **kw})
    out = run_sandboxed(spec, lim, on_line=lambda s, l: lines.append((s, l)), should_cancel=lambda: False)
    return out, lines


def test_static_circuit_execution():
    spec = {"kind": "circuit", "circuit": {"num_qubits": 1, "num_clbits": 1, "operations": [{"gate": "x", "qubits": [0]}, {"gate": "measure", "qubits": [0], "clbits": [0]}]}, "shots": 10, "seed": 1}
    out, _ = run(spec)
    assert out.outcome == "completed" and out.result["result"]["counts"] == {"1": 10}


def test_limit_clamps_to_an_inherited_hard_limit(monkeypatch):
    """A parent-imposed cap must not make the sandbox fail in preexec_fn."""
    calls = []
    monkeypatch.setattr(resource, "getrlimit", lambda _kind: (512, 1024))
    monkeypatch.setattr(resource, "setrlimit", lambda kind, pair: calls.append((kind, pair)))
    assert _set_limit(resource.RLIMIT_AS, 2048) == (1024, 1024)
    assert calls == [(resource.RLIMIT_AS, (1024, 1024))]


def test_environment_is_scrubbed(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://secret")
    out, lines = run({"kind": "native", "source": "import os\nprint(sorted(k for k in os.environ if 'DATABASE' in k or 'SECRET' in k))"})
    assert ("stdout", "[]") in lines


def test_wall_clock_timeout():
    t0 = time.time()
    out, _ = run({"kind": "native", "source": "import time\ntime.sleep(30)"}, wall_seconds=1)
    assert out.outcome == "timeout" and time.time() - t0 < 5


def test_cpu_limit_kills_busy_loop():
    out, _ = run({"kind": "native", "source": "while True: pass"}, cpu_seconds=1, wall_seconds=20)
    assert out.outcome in ("killed", "timeout")


def test_memory_limit():
    out, _ = run({"kind": "native", "source": "x = bytearray(1500 * 1024 * 1024)\nprint('allocated')"}, memory_mb=512)
    if sys.platform == "darwin":
        # macOS can reject RLIMIT_AS changes while still exposing the constant.
        # The execution manifest must disclose that this worker is best-effort.
        assert out.isolation["memory_limit"] == "best_effort_macos"
        return
    assert out.outcome != "completed" or not out.result.get("ok")


def test_output_cap():
    out, _ = run({"kind": "native", "source": "print('x' * 100000)\nprint('y' * 100000)"}, max_output_bytes=50_000)
    assert out.outcome == "killed" and "Output exceeded" in out.message


def test_cancellation():
    lines = []
    start = time.time()
    out = run_sandboxed({"kind": "native", "source": "import time\nwhile True: time.sleep(0.1)"}, SandboxLimits(wall_seconds=30),
                        on_line=lambda s, l: lines.append(l), should_cancel=lambda: time.time() - start > 0.8)
    assert out.outcome == "cancelled" and time.time() - start < 5


def test_subprocess_blocked_in_native_mode():
    out, lines = run({"kind": "native", "source": "import subprocess\ntry:\n    subprocess.run(['id'])\n    print('spawned')\nexcept PermissionError:\n    print('blocked')"})
    assert ("stdout", "blocked") in lines


def test_isolated_jobs_disable_bytecode_writes():
    out, lines = run({"kind": "native", "source": "import sys\nprint('bytecode_disabled', sys.dont_write_bytecode)"})
    assert out.outcome == "completed"
    assert ("stdout", "bytecode_disabled True") in lines
