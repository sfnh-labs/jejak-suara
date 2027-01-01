"""Where the face is in each figure's portrait, for the comic on the home page.

An avatar is a crop of its portrait around the face, so finding the one in the
other gives the face. Writes web/src/lib/tokoh-faces.json: figure id to the
crop's centre and side, as shares of the portrait's width and height (the side
of its width). Run it again after adding portraits. Needs opencv-python.
"""
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2

WEB = Path(__file__).resolve().parent.parent / "web"


def find(portrait, avatar):
    best = (-1.0, 0, 0, 1)

    def attempt(within, sides, shrink=1):
        nonlocal best
        for side in sides:
            small = cv2.resize(avatar, (side // shrink, side // shrink), interpolation=cv2.INTER_AREA)
            _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(within, small, cv2.TM_CCOEFF_NORMED))
            best = max(best, (score, x * shrink, y * shrink, side))

    # Roughly on a quarter-size copy, then closely around the best of those.
    most = min(portrait.shape)
    attempt(cv2.resize(portrait, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA), range(60, most + 1, 8), 4)
    _, x, y, side = best
    left, top = max(0, x - 24), max(0, y - 24)
    near = portrait[top:y + side + 24, left:x + side + 24]
    best = (-1.0, 0, 0, 1)
    attempt(near, range(max(40, side - 12), min(*near.shape, side + 12) + 1, 2))
    score, x, y, side = best
    return score, x + left, y + top, side


def face(file):
    """A figure, how sure the match is, and where the face is. None without a portrait."""
    cv2.setNumThreads(1)
    figure = file.stem.removesuffix("-avatar")
    whole = file.with_name(f"{figure}.webp")
    if not whole.exists():
        return None
    portrait = cv2.imread(str(whole), cv2.IMREAD_GRAYSCALE)
    score, x, y, side = find(portrait, cv2.imread(str(file), cv2.IMREAD_GRAYSCALE))
    h, w = portrait.shape
    return figure, score, [round((x + side / 2) / w, 3), round((y + side / 2) / h, 3), round(side / w, 3)]


def main():
    faces = {}
    with ProcessPoolExecutor(4) as pool:
        for figure, score, at in filter(None, pool.map(face, sorted((WEB / "public/images/tokoh").glob("*-avatar.webp")))):
            if score < 0.9:
                print(f"{figure}: no sure match ({score:.2f}), left out")
            else:
                faces[figure] = at
    lines = ",\n".join(f"  {json.dumps(k)}: {json.dumps(v)}" for k, v in sorted(faces.items()))
    (WEB / "src/lib/tokoh-faces.json").write_text("{\n" + lines + "\n}\n")
    print(f"{len(faces)} faces")


if __name__ == "__main__":
    main()
