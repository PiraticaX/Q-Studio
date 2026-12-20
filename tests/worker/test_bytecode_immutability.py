"""The isolated Windows executor must not change installed runtime resources."""
import os
import subprocess
from qstudio_worker.sandbox import SandboxLimits
from qstudio_worker.windows_runner import run_validated


def test_windows_executor_imports_without_writing_to_package(tmp_path, monkeypatch):
    if os.name != 'nt':
        monkeypatch.setattr(subprocess, 'CREATE_NO_WINDOW', 0, raising=False)
    package = tmp_path / 'qstudio_worker'
    package.mkdir()
    (package / '__init__.py').write_text('')
    (package / 'runner.py').write_text(
        'import sys,json\nfrom pathlib import Path\n'
        'def main():\n'
        ' Path("result.json").write_text(json.dumps({"ok": True, "no_bytecode": sys.dont_write_bytecode}))\n'
        ' return 0\n')
    result = run_validated({'kind': 'circuit'}, SandboxLimits(wall_seconds=10),
                           lambda *_: None, lambda: False, str(tmp_path))
    assert result.outcome == 'completed'
    assert result.result['no_bytecode'] is True
    assert not (package / '__pycache__').exists()
