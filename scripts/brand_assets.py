"""Derive favicon and size variants from the official QIRIS logo files.

The artwork is only resampled (Lanczos) — never redrawn, recoloured or cropped
beyond its original canvas — and transparency is preserved.
"""
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parents[1] / "brand"
mark = Image.open(ROOT / "qiris-mark.png").convert("RGBA")
for size in (16, 32, 48, 64, 128, 180, 192, 512):
    mark.resize((size, size), Image.LANCZOS).save(ROOT / f"qiris-mark-{size}.png", optimize=True)
mark.resize((48, 48), Image.LANCZOS).save(ROOT / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])
word = Image.open(ROOT / "qiris-wordmark-dark.jpg").convert("RGB")
w, h = word.size
for width in (396, 792):
    word.resize((width, round(h * width / w)), Image.LANCZOS).save(ROOT / f"qiris-wordmark-dark-{width}.png", optimize=True)
print("brand assets written to", ROOT)
