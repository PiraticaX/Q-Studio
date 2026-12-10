import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_rewrite_rejects_changed_facts(tmp_path):
    node = shutil.which("node")
    supported = Path("/opt/homebrew/opt/node@22/bin/node")
    if supported.exists():
        node = str(supported)
    bundle = tmp_path / "validation.cjs"
    subprocess.run([str(ROOT / "apps/web/node_modules/.bin/esbuild"),
                    str(ROOT / "apps/web/src/lib/evidenceValidation.ts"),
                    "--bundle", "--platform=node", "--format=cjs", f"--outfile={bundle}"], check=True)
    script = "const {validateRewrite:v}=require(process.argv[1]); console.log(JSON.stringify([" + ",".join(
        f"v({json.dumps(source)},{json.dumps(draft)}).accepted" for source, draft in [
            ("The run failed after 12 ms.", "The run succeeded after 12 ms."),
            ("Only simulator results include statevectors.", "Hardware results include statevectors."),
            ("The cost may be 12.", "The cost may be 120."),
            ("The run failed.", "The run failed."),
            ("The run failed.", "<script>run()</script>"),
            ("Alice controls Bob.", "Bob controls Alice."),
            ("The run failed. Retry may incur a charge.", "The run failed."),
            ("Q0 controls q1.", "Q1 controls q0."),
            ("The result is < 12.", "The result is > 12."),
            ("Hardware cannot return a statevector.", "Hardware can return a statevector."),
        ]) + "]));"
    result = subprocess.run([node, "-e", script, str(bundle)], check=True, capture_output=True, text=True)
    assert json.loads(result.stdout) == [False, False, False, True, False, False, False, False, False, False]
