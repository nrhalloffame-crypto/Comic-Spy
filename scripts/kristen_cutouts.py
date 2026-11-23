"""Make Kristen's walking-host cut-outs from the owner's reference collection (a .docx of 20 white-background
images, one per "NN Title" heading). Usage: python scripts/kristen_cutouts.py <collection.docx>

The background is the near-white area connected to the image border; the black line art stops the fill, so her
white fur stays. Each pose is scaled to the frame height in POSES so she is one size in every pose, and its
body centre (anchor_x) is recorded in assets/kristen/cutouts/poses.yaml. Re-run after the collection changes.
"""
from __future__ import annotations

import sys
from collections import deque
from io import BytesIO
from pathlib import Path

import docx
import numpy as np
import yaml
from PIL import Image, ImageFilter

OUT = Path(__file__).resolve().parents[1] / "assets" / "kristen" / "cutouts"
# heading number -> (name, height in frame pixels, facing, kind)
POSES = {
    1: ("seated_front", 500, "front", "sit"), 2: ("seated_left", 500, "left", "sit"),
    3: ("seated_right", 500, "right", "sit"), 4: ("seated_three_quarter", 500, "right", "sit"),
    5: ("walk_forward", 520, "front", "stand"), 6: ("resting_crossed_paws", 420, "front", "sit"),
    7: ("adjusting_glasses", 500, "right", "sit"), 8: ("inspecting_clue", 500, "right", "sit"),
    9: ("speaking", 500, "right", "sit"), 10: ("surprised", 500, "right", "sit"),
    11: ("walk_left_extended", 400, "left", "walk"), 12: ("walk_left_passing", 400, "left", "walk"),
    13: ("walk_right_extended", 369, "right", "walk"), 14: ("walk_right_passing", 391, "right", "walk"),
    15: ("walk_toward_right_step", 500, "front", "walk"), 16: ("walk_toward_left_step", 500, "front", "walk"),
    17: ("walk_diagonal_left", 450, "left", "walk"), 18: ("walk_diagonal_right", 410, "right", "walk"),
    19: ("walk_away_left", 400, "away", "walk"), 20: ("walk_away_right", 400, "away", "walk"),
}
HEADER = """# Kristen cut-outs for the walking host (owner's reference collection, 2026-11-23:
# "Kristen Animation References", 20 white-background images). Backgrounds removed by
# scripts/kristen_cutouts.py, scaled so she is one size in every pose (frame pixels at 1080x1920).
# facing: where she looks; kind: sit / stand / walk; anchor_x: her body's centre (0-1 of the width), used to line
# up walk frames so she doesn't jitter sideways.
"""


def cut_out(im: Image.Image) -> Image.Image:
    a = np.asarray(im.convert("RGB")).astype(int)
    h, w, _ = a.shape
    white = (a.min(axis=2) >= 225) & ((a.max(axis=2) - a.min(axis=2)) <= 18)
    bg = np.zeros((h, w), bool)
    q = deque()
    for y, x in [*((0, x) for x in range(w)), *((h - 1, x) for x in range(w)),
                 *((y, 0) for y in range(h)), *((y, w - 1) for y in range(h))]:
        if white[y, x] and not bg[y, x]:
            bg[y, x] = True
            q.append((y, x))
    while q:
        y, x = q.popleft()
        for ny, nx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
            if 0 <= ny < h and 0 <= nx < w and white[ny, nx] and not bg[ny, nx]:
                bg[ny, nx] = True
                q.append((ny, nx))
    alpha = Image.fromarray(((~bg) * 255).astype("uint8")).filter(ImageFilter.MinFilter(3)) \
        .filter(ImageFilter.GaussianBlur(0.8))
    out = im.convert("RGBA")
    out.putalpha(alpha)
    return out.crop(out.getbbox())


def images_by_heading(path: Path) -> dict[int, Image.Image]:
    d = docx.Document(str(path))
    rels = {r.rId: r.target_part for r in d.part.rels.values() if "image" in r.reltype}
    out, number = {}, None
    for p in d.paragraphs:
        if p.style.name.startswith("Heading") and p.text[:2].isdigit():
            number = int(p.text[:2])
        for blip in p._p.xpath(".//a:blip"):
            rid = blip.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed")
            if number in POSES and number not in out:
                out[number] = Image.open(BytesIO(rels[rid].blob))
    return out


def main(collection: str) -> None:
    images = images_by_heading(Path(collection))
    missing = sorted(set(POSES) - set(images))
    if missing:
        sys.exit(f"collection is missing poses {missing}")
    OUT.mkdir(parents=True, exist_ok=True)
    meta = {}
    for n, (name, height, facing, kind) in POSES.items():
        im = cut_out(images[n])
        im = im.resize((max(1, round(im.width * height / im.height)), height), Image.LANCZOS)
        a = np.asarray(im)[:, :, 3].astype(float)[int(height * 0.4):]   # body and legs, not the raised tail
        cx = float((a.sum(axis=0) * np.arange(im.width)).sum() / a.sum())
        im.save(OUT / f"{name}.png", optimize=True)
        meta[name] = {"n": n, "facing": facing, "kind": kind, "anchor_x": round(cx / im.width, 3), "width": im.width}
    (OUT / "poses.yaml").write_text(HEADER + yaml.safe_dump(meta, sort_keys=False))
    print(f"{len(meta)} cut-outs in {OUT}")


if __name__ == "__main__":
    main(sys.argv[1])
