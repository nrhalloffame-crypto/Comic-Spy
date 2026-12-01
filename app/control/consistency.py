"""Automatic consistency check for stop-motion poses (docs/STOP_MOTION.md).

Each frame is compared with its neighbours in time, on the part of the picture the viewer sees:

- background drift: where the two neighbours agree with each other (the still parts: hallway, crowd), this frame
  should agree with them too. A high score means the set, camera or crowd jumped for one frame.
- novelty: for every small cell of this frame, the closest-looking cell nearby (±2 cells, so ordinary movement is
  allowed) in either neighbour. A few cells with nothing like them nearby means something appeared that isn't in
  the frames around it: stray text, a different face, a shirt that changed colour.

A frame is flagged when a score is well above the sequence's own typical level and above an absolute floor (big
motions such as a fall raise every frame of a beat, so the bar is relative). Flagged frames are redrawn (that frame
only, its neighbours stay) up to `tries` times; anything still flagged is reported for review. The first key pose
is never redrawn automatically: everything else was drawn from it.

What this cannot catch: a mistake shared by neighbouring frames (they agree with each other), so the contact-sheet
review stays.
"""
from __future__ import annotations

import json
import math
import statistics
from dataclasses import asdict, dataclass, field
from pathlib import Path

from PIL import Image

GRID_FULL = (27, 48)        # cells across × down for a full 9:16 frame (about 40 px cells at 1080 × 1920)
GRID_SQUARE = (36, 36)      # for a panel shown as its centre square (P2's screen layout)
SEARCH = 2                  # cells of movement allowed between neighbouring frames
STILL = 10.0                # colour distance under which the two neighbours count as agreeing (0–441)
TOP_SHARE = 0.03            # novelty = mean of the most novel 3 % of cells
BG_FLOOR, BG_RATIO = 9.0, 2.5
NOVELTY_FLOOR, NOVELTY_RATIO = 40.0, 2.5
MIN_STILL_SHARE = 0.25      # fewer still cells than this: too much motion to judge the background


@dataclass
class FrameScore:
    id: str
    at: float
    background: float | None
    novelty: float
    still_share: float
    flagged: bool = False
    reasons: list[str] = field(default_factory=list)


def _cells(path: Path, square: bool) -> list[tuple[int, int, int]]:
    im = Image.open(path).convert("RGB")
    w, h = im.size
    if square and h > w:
        top = (h - w) // 2
        im = im.crop((0, top, w, top + w))
    gw, gh = GRID_SQUARE if square else GRID_FULL
    small = im.resize((gw, gh), Image.BOX)
    getter = getattr(small, "get_flattened_data", None) or small.getdata
    return list(getter())


def _novelty(cur, other, gw: int, gh: int) -> list[float]:
    out = []
    for y in range(gh):
        for x in range(gw):
            v = cur[y * gw + x]
            best = math.inf
            for yy in range(max(0, y - SEARCH), min(gh, y + SEARCH + 1)):
                row = yy * gw
                for xx in range(max(0, x - SEARCH), min(gw, x + SEARCH + 1)):
                    d = math.dist(v, other[row + xx])
                    if d < best:
                        best = d
            out.append(best)
    return out


def score(frames_dir: Path, frames: list[dict], square: bool = False) -> list[FrameScore]:
    """frames: the manifest's frames in time order ({"file": "k0.png", "at": 0.0}, ...)."""
    gw, gh = GRID_SQUARE if square else GRID_FULL
    cells = [_cells(frames_dir / f["file"], square) for f in frames]
    out: list[FrameScore] = []
    n = len(frames)
    for i, f in enumerate(frames):
        fid = Path(f["file"]).stem
        if n < 3:
            out.append(FrameScore(fid, f["at"], None, 0.0, 0.0))
            continue
        a, b = (i - 1, i + 1) if 0 < i < n - 1 else ((1, 2) if i == 0 else (n - 2, n - 3))
        cur, na, nb = cells[i], cells[a], cells[b]
        nov = [min(p, q) for p, q in zip(_novelty(cur, na, gw, gh), _novelty(cur, nb, gw, gh))]
        k = max(1, int(len(nov) * TOP_SHARE))
        novelty = sum(sorted(nov)[-k:]) / k
        if 0 < i < n - 1:
            still = [j for j in range(len(cur)) if math.dist(na[j], nb[j]) < STILL]
            ref = [tuple((p + q) / 2 for p, q in zip(na[j], nb[j])) for j in range(len(cur))]
        else:  # an end frame: its two nearest frames are on the same side; compare with the closest one
            still = [j for j in range(len(cur)) if math.dist(na[j], nb[j]) < STILL]
            ref = na
        share = len(still) / len(cur)
        bg = (sum(math.dist(cur[j], ref[j]) for j in still) / len(still)) if share >= MIN_STILL_SHARE else None
        out.append(FrameScore(fid, f["at"], None if bg is None else round(bg, 2), round(novelty, 2), round(share, 2)))
    bgs = [s.background for s in out if s.background is not None]
    novs = [s.novelty for s in out]
    bg_bar = max(BG_FLOOR, BG_RATIO * statistics.median(bgs)) if bgs else math.inf
    nov_bar = max(NOVELTY_FLOOR, NOVELTY_RATIO * statistics.median(novs)) if novs else math.inf
    for s in out:
        if s.background is not None and s.background > bg_bar:
            s.reasons.append(f"background/crowd jumped ({s.background:.1f} > {bg_bar:.1f})")
        if s.novelty > nov_bar:
            s.reasons.append(f"something appeared or changed ({s.novelty:.1f} > {nov_bar:.1f})")
        s.flagged = bool(s.reasons)
    return out


def write_report(out_dir: Path, scores: list[FrameScore], rounds: list[dict]) -> Path:
    path = out_dir / "check.json"
    flagged = [s.id for s in scores if s.flagged]
    path.write_text(json.dumps({"flagged": flagged, "rounds": rounds, "frames": [asdict(s) for s in scores]},
                               indent=2) + "\n")
    return path
