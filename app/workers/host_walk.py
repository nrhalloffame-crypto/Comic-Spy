"""Kristen walks through a panel as a cut-out (owner's choice 2026-11-23, after Veo warped her face, made her walk
upright and refused panels for copyright).

The "fake walk" from the Module 7 course (#191 2:23): her two walk frames alternate as she slides in, with a dip
on each contact (C-M7-02); the frames change with the distance covered, so her paws keep pace with the ground and
she slows into the stop (C-M7-03); a soft contact shadow sits under her (C-M7-09); at the stop she changes to a
held pose (C-M7-06), facing the way she walked. Drawn onto the panel's own art, so the panel's arrows and circles
still line up. The result is the panel's clip; its last frame holds for the rest of the panel.
"""
from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

from app.config import REPO_ROOT

if TYPE_CHECKING:       # Pillow is only in the render image; planning needs the names and the timeline only
    from PIL import Image

CUTOUTS = REPO_ROOT / "assets" / "kristen" / "cutouts"
FPS, WIDTH, HEIGHT = 30, 1080, 1920
GROUND_Y = 1290          # her paws: just above the narration boxes (y 1330) and YouTube's bottom buttons
STOPS = {"left": 0.27, "centre": 0.5, "right": 0.73}
ENTRANCES = ("left", "right", "background")
STOP_POSES = ("speaking", "inspecting_clue", "adjusting_glasses", "surprised", "seated_three_quarter",
              "seated_front", "resting_crossed_paws")
WALKS = {"right": ("walk_left_extended", "walk_left_passing"),          # entering from the right: walks left
         "left": ("walk_right_extended", "walk_right_passing"),
         "background": ("walk_toward_right_step", "walk_toward_left_step")}
STEP_PX = 110            # distance per walk frame: frames follow distance, so paws don't skate
SPEED = 480              # px per second at full pace
DIP = {0: 7, 1: -5}      # contact frame dips, passing frame rises (C-M7-02)
SETTLE = 0.7             # seconds held on the stop pose before the clip ends (the last frame then holds)


class HostWalkError(Exception):
    pass


@dataclass(frozen=True)
class Walk:
    enter_from: str      # left | right | background
    stop_at: str         # left | centre | right
    stop_pose: str
    start: float = 0.35  # after the panel's transition


def poses() -> dict:
    return yaml.safe_load((CUTOUTS / "poses.yaml").read_text())


def _sprite(name: str, flip: bool = False) -> Image.Image:
    from PIL import Image, ImageOps

    im = Image.open(CUTOUTS / f"{name}.png").convert("RGBA")
    return ImageOps.mirror(im) if flip else im


def _ease_out(u: float) -> float:
    """Constant pace, slowing over the last third into the stop."""
    u = min(max(u, 0.0), 1.0)
    k = 2 / 3
    if u <= k:
        return u / (k + (1 - k) / 2)
    v = (u - k) / (1 - k)
    return (k + (1 - k) * (v - v * v / 2)) / (k + (1 - k) / 2)


def timeline(walk: Walk) -> tuple[float, list[tuple[float, str, float, float, float, bool]]]:
    """(walk seconds, frames): for each video frame (t, sprite, x centre, paw y, scale, mirrored)."""
    if walk.enter_from not in ENTRANCES or walk.stop_at not in STOPS or walk.stop_pose not in STOP_POSES:
        raise HostWalkError(f"unknown walk {walk}")
    meta = poses()
    a, b = WALKS[walk.enter_from]
    stop_x = STOPS[walk.stop_at] * WIDTH
    if walk.enter_from == "background":
        start_x, start_y, start_s = stop_x, GROUND_Y - 260, 0.55
        distance = 520.0                                     # felt distance: she grows as she comes forward
    else:
        half = meta[a]["width"] / 2
        start_x = -half if walk.enter_from == "left" else WIDTH + half
        start_y, start_s = GROUND_Y, 1.0
        distance = abs(stop_x - start_x)
    seconds = max(distance / SPEED, 1.2) * 1.2               # the slow-down adds about a fifth
    facing = "right" if walk.enter_from == "left" else "left" if walk.enter_from == "right" else "front"
    want = meta[walk.stop_pose]["facing"]
    flip_stop = facing in ("left", "right") and want in ("left", "right") and want != facing
    frames = []
    total = walk.start + seconds + SETTLE
    for i in range(round(total * FPS) + 1):
        t = i / FPS
        if t < walk.start:
            frames.append((t, "", 0.0, 0.0, 0.0, False))      # not in shot yet
            continue
        u = (t - walk.start) / seconds
        if u < 1:
            f = _ease_out(u)
            step = int(f * distance // STEP_PX) % 2
            x = start_x + (stop_x - start_x) * f
            y = start_y + (GROUND_Y - start_y) * f + DIP[step] * (1 - f * 0.5)
            s = start_s + (1 - start_s) * f
            frames.append((t, (a, b)[step], x, y, s, False))
        else:
            frames.append((t, walk.stop_pose, stop_x, float(GROUND_Y), 1.0, flip_stop))
    return seconds, frames


def _shadow(width: int) -> Image.Image:
    from PIL import Image, ImageDraw, ImageFilter

    w, h = max(int(width * 0.8), 40), 46
    im = Image.new("RGBA", (w + 40, h + 40), (0, 0, 0, 0))
    ImageDraw.Draw(im).ellipse((20, 20, 20 + w, 20 + h), fill=(0, 0, 0, 95))
    return im.filter(ImageFilter.GaussianBlur(9))


def compose(background: Image.Image, sprite: str, x: float, y: float, scale: float, flip: bool,
            cache: dict) -> Image.Image:
    from PIL import Image

    frame = background.copy()
    if not sprite:
        return frame
    key = (sprite, flip, round(scale, 2))
    if key not in cache:
        im = _sprite(sprite, flip)
        if scale != 1.0:
            im = im.resize((max(1, int(im.width * scale)), max(1, int(im.height * scale))), Image.LANCZOS)
        anchor = poses()[sprite]["anchor_x"]
        cache[key] = (im, (1 - anchor) if flip else anchor, _shadow(im.width))
    im, anchor, shadow = cache[key]
    left = round(x - anchor * im.width)
    frame.alpha_composite(shadow, (int(x - shadow.width / 2), int(y - shadow.height / 2)))
    frame.alpha_composite(im, (left, round(y - im.height)))
    return frame


def fit(panel: Path) -> Image.Image:
    """The panel art filling the 9:16 frame, as the renderer crops it."""
    from PIL import Image, ImageOps

    return ImageOps.fit(Image.open(panel).convert("RGBA"), (WIDTH, HEIGHT), Image.LANCZOS)


def render_walk(ffmpeg: str, panel: Path, walk: Walk, out: Path) -> Path:
    """The panel with Kristen walking in and stopping, as an H.264 clip."""
    _, frames = timeline(walk)
    background, cache = fit(panel), {}
    cmd = [ffmpeg, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{WIDTH}x{HEIGHT}",
           "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
           "-pix_fmt", "yuv420p", str(out)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for _, sprite, x, y, s, flip in frames:
            proc.stdin.write(compose(background, sprite, x, y, s, flip, cache).convert("RGB").tobytes())
        proc.stdin.close()
    except BrokenPipeError:
        pass
    err = proc.stderr.read().decode(errors="replace")
    if proc.wait() != 0:
        raise HostWalkError(f"walk clip failed: {err.strip()[-400:]}")
    return out
