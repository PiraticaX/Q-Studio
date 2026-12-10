"""Build the browser's offline evidence phrasing model from shipped knowledge."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]


def train():
    counts = Counter()
    digest = hashlib.sha256()
    for path in sorted((ROOT / "knowledge").rglob("*.md")):
        raw = path.read_bytes()
        digest.update(hashlib.sha256(raw).digest())
        body = raw.decode().split("---", 2)[-1]
        for sentence in re.split(r"[.!?\n]+", body.lower()):
            words = re.findall("[a-z]+", sentence)
            if words:
                counts.update(zip(["^", *words], [*words, "$"]))
    return {"format": "qstudio.bigram/1", "name": "Q-Studio Knowledge English",
            "provenance": "Q-Studio knowledge corpus " + digest.hexdigest(),
            "license": "See Q-Studio repository LICENSE", "pairs": [
                [a, b, n] for (a, b), n in sorted(counts.items())]}


if __name__ == "__main__":
    path = ROOT / "apps/web/public/models/qstudio-en.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(train(), separators=(",", ":")) + "\n")
