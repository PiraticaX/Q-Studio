"""Stage independently installed runtimes and project resources for electron-builder."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

DESKTOP = Path(__file__).resolve().parent
REPO = DESKTOP.parents[1]
RUNTIME = DESKTOP / "runtime"


def mac_postgres(source, target):
    """Relocate a Homebrew PostgreSQL tree and its non-system dylib dependencies."""
    (target / "bin").mkdir(parents=True)
    (target / "lib").mkdir()
    for name in ("postgres", "pg_ctl", "initdb", "pg_dump", "pg_restore"):
        shutil.copy2(source / "bin" / name, target / "bin" / name)
    share = source / "share" / "postgresql@16"
    if not share.exists():
        share = source / "share" / "postgresql"
    shutil.copytree(share, target / "share")
    for notice in ("COPYRIGHT", "LICENSE"):
        if (source / notice).is_file():
            shutil.copy2(source / notice, target / notice)
    visits = list((target / "bin").iterdir())
    origins = {binary: source / "bin" / binary.name for binary in visits}
    for binary in visits:
        binary.chmod(0o755)
        links = subprocess.check_output(["otool", "-L", binary], text=True).splitlines()[1:]
        for line in links:
            dependency = line.strip().split(" (", 1)[0]
            if dependency.startswith("@loader_path/"):
                local = origins[binary].parent / dependency.removeprefix("@loader_path/")
            elif dependency.startswith("/opt/homebrew/"):
                local = Path(dependency)
            else:
                continue
            name = local.name
            bundled = target / "lib" / name
            if not bundled.exists():
                shutil.copyfile(local, bundled)
                visits.append(bundled)
                origins[bundled] = local.resolve()
            replacement = f"@loader_path/{'../lib/' if binary.parent.name == 'bin' else ''}{name}"
            subprocess.run(["install_name_tool", "-change", dependency, replacement, binary], check=True)
        if binary.parent.name == "lib":
            subprocess.run(["install_name_tool", "-id", f"@loader_path/{binary.name}", binary], check=True)
        subprocess.run(["codesign", "--force", "--sign", "-", binary], check=True)
    # PostgreSQL's compiled package-relative share suffix is retained.
    nested = target / "share" / share.name
    nested.mkdir()
    for path in list((target / "share").iterdir()):
        if path != nested:
            os.symlink("../" + path.name, nested / path.name)


def main():
    python, postgres = (Path(value).resolve() for value in sys.argv[1:3])
    if RUNTIME.exists():
        raise SystemExit("Move the previous runtime out of the way before staging")
    shutil.copytree(python, RUNTIME / "python", symlinks=True)
    if sys.platform == "darwin":
        mac_postgres(postgres, RUNTIME / "postgres")
    elif sys.platform == "win32":
        shutil.copytree(postgres, RUNTIME / "postgres")
    else:
        raise SystemExit("Stage desktop resources on the target OS")
    for component in ("apps/api", "apps/worker", "packages/quantum-core", "packages/design-system",
                      "database", "brand", "knowledge", "apps/web/dist"):
        shutil.copytree(REPO / component, RUNTIME / "repo" / component,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".env"))
    shutil.copy2(REPO / "LICENSE", RUNTIME / "repo" / "LICENSE")
    shutil.copy2(REPO / "docs" / "DESKTOP.md", RUNTIME / "repo" / "DESKTOP.md")
    exe = RUNTIME / "python" / ("python.exe" if os.name == "nt" else "bin/python3")
    subprocess.run(["uv", "pip", "install", "--link-mode", "copy", "--break-system-packages", "--python", exe, "-r",
                    REPO / "apps/api/requirements.txt"], check=True)


if __name__ == "__main__":
    main()
