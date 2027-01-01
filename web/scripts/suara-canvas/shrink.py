"""Prints {path: base64 webp} for the pictures listed, at the size the canvas shows them. Needs Pillow."""
import base64, io, json, os, sys
from concurrent.futures import ThreadPoolExecutor
from PIL import Image

root, listed = sys.argv[1], open(sys.argv[2]).read().split("\n")

def small(path):
    side = 160 if path.endswith("-avatar.webp") else 800 if "/peristiwa/" in path else 520
    with Image.open(root + path) as im:
        im = im.convert("RGB")
        im.thumbnail((side, side * 2), Image.LANCZOS)
        out = io.BytesIO()
        im.save(out, "WEBP", quality=60, method=4)
    return path, base64.b64encode(out.getvalue()).decode()

with ThreadPoolExecutor(6) as pool:
    print(json.dumps(dict(pool.map(small, [p for p in listed if os.path.exists(root + p)]))))
