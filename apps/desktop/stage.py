"""Stage independently installed runtimes and project resources for electron-builder."""
import os
import platform
from pathlib import Path
import shutil
import subprocess
import sys

DESKTOP = Path(__file__).resolve().parent
REPO = DESKTOP.parents[1]
RUNTIME = DESKTOP / "runtime"


def main():
    python = Path(sys.argv[1]).resolve()
    if RUNTIME.exists():
        raise SystemExit("Move the previous runtime out of the way before staging")
    shutil.copytree(python, RUNTIME / "python", symlinks=True)
    for component in ("apps/api", "apps/worker", "packages/quantum-core", "packages/design-system",
                      "database", "brand", "knowledge", "apps/web/dist"):
        shutil.copytree(REPO / component, RUNTIME / "repo" / component,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".env"))
    shutil.copy2(REPO / "LICENSE", RUNTIME / "repo" / "LICENSE")
    shutil.copy2(REPO / "docs" / "DESKTOP.md", RUNTIME / "repo" / "DESKTOP.md")
    exe = RUNTIME / "python" / ("python.exe" if os.name == "nt" else "bin/python3")
    subprocess.run(["uv", "pip", "install", "--link-mode", "copy", "--only-binary", "cryptography", "--break-system-packages", "--python", exe, "-r",
                    REPO / "apps/api/requirements.txt"], check=True)
    # Never ship a runtime that imports a host-specific OpenSSL or a different
    # architecture. This catches Homebrew-linked extensions before packaging.
    if sys.platform == "darwin":
        if platform.machine() != "arm64":
            raise SystemExit(f"Mac Apple Silicon package requires an arm64 runner, got {platform.machine()}")
        subprocess.run([str(exe), "-c", "import cryptography; from cryptography.hazmat.primitives.ciphers.aead import AESGCM; print(cryptography.__version__)"], check=True)


if __name__ == "__main__":
    main()
