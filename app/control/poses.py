"""Stop-motion pose sequences (docs/STOP_MOTION.md).

An action beat (a swing, a fall, a cheer) becomes a few key poses, each a full picture in the house style.
The image model draws pose N from the approved panel (style, setting, camera), pose N-1 (continuity) and the
official cast pictures (faces, hair, clothes), changing only what the pose description says. The render engine
then plays the poses with holds, impact flashes and camera shake (render3d/src/shots/PoseShot.tsx).

Sequences are written by hand in assets/poses/<CODE>_<PANEL>.yaml:

    episode: CS-002
    panel: P2
    sequence: fight
    duration: 7.266              # seconds the panel is on screen
    cast: [peter_parker, flash_thompson]
    frames:
      - {at: 0.0, pose: "Flash pulls his fist back ..."}
      - {at: 0.8, pose: "...", impact: false}

Every request is recorded in pose_frames and counts toward IMAGE_SPEND_LIMIT_USD with panel drawings.
Frames already drawn (same sequence file) are kept; `redo` names frames to draw again.
"""
from __future__ import annotations

import hashlib
import json
import tempfile
from dataclasses import dataclass
from pathlib import Path

import yaml

from app.adapters.http import ProviderError
from app.adapters.vertex import ImagePrices
from app.config import REPO_ROOT
from app.control.cast import load_cast
from app.control.images import approved_images, estimate_cost, total_spend, _current  # noqa: PLC2701
from app.contracts.handoffs import Storyboard

POSE_DIR = REPO_ROOT / "assets" / "poses"
OUT_ROOT = REPO_ROOT / "build" / "poses"
MAX_FRAMES = 16

RULES = """Rules:
- Keep EVERYTHING the same as the previous frame except what this frame's pose says: the hallway, the camera \
angle, lens and framing, the lighting, the line work and colouring, every crowd member's position, face and \
clothes. This is one frame of an animation; it must cut smoothly against the previous frame.
- Peter Parker and Flash Thompson must match their official pictures exactly: same face, hair, glasses (Peter \
only), clothes and colours in every frame.
- Original artwork in the same house style as the approved panel. Never draw a real actor's likeness, never \
copy a film frame or published comic panel, no logos or trademarked insignia.
- No text of any kind, no red circle, no frame border, no speech bubbles, no sound-effect lettering.
- Motion is shown by the pose itself; small speed lines are fine, motion blur is not."""


class PoseError(RuntimeError):
    pass


@dataclass
class FrameOutcome:
    index: int
    cost: float = 0.0
    skipped: str | None = None
    error: str | None = None
    path: Path | None = None


def load_sequence(path: Path) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    frames = data.get("frames") or []
    if not frames:
        raise PoseError(f"{path.name}: no frames")
    if len(frames) > MAX_FRAMES:
        raise PoseError(f"{path.name}: {len(frames)} frames; at most {MAX_FRAMES} per sequence")
    times = [float(f["at"]) for f in frames]
    if times[0] != 0 or times != sorted(times) or len(set(times)) != len(times):
        raise PoseError(f"{path.name}: frame times must start at 0 and increase")
    if times[-1] >= float(data["duration"]):
        raise PoseError(f"{path.name}: the last frame starts after the panel ends")
    for key in ("episode", "panel", "sequence", "duration"):
        if key not in data:
            raise PoseError(f"{path.name}: missing {key!r}")
    return data


def frame_prompt(seq: dict, index: int, cast_names: list[str]) -> str:
    frame = seq["frames"][index]
    first = index == 0
    images = ["Image 1 is the approved panel for this moment: it sets the house style, the hallway, the camera "
              "and the crowd."]
    n = 2
    if not first:
        images.append(f"Image {n} is the previous frame of this animation: continue from it.")
        n += 1
    for name in cast_names:
        images.append(f"Image {n} is the official look of {name}.")
        n += 1
    base = "image 1" if first else "image 2"
    return "\n".join([
        f"Draw frame {index + 1} of {len(seq['frames'])} of a short stop-motion comic animation, 9:16.",
        *images,
        f"Redraw {base} with the same scene and camera, changing only this: {frame['pose'].strip()}",
        RULES,
    ])


def _record(conn, seq: dict, index: int, model: str, size: str, prompt: str, *, tin=None, tout=None,
            cost: float, outcome: str, error: str | None = None, sha: str | None = None) -> None:
    conn.execute("""INSERT INTO pose_frames (episode_code, panel_id, sequence, frame_index, model, image_size, prompt,
                                             input_tokens, output_tokens, est_cost_usd, outcome, error, sha256)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                 (seq["episode"], seq["panel"], seq["sequence"], index, model, size, prompt, tin, tout, cost,
                  outcome, error, sha))


def approved_panel(conn, store, code: str, panel_id: str, tmp: Path) -> tuple[bytes, str]:
    _, _, rev_id, _, content = _current(conn, code)
    img = approved_images(conn, rev_id, Storyboard.model_validate(content)).get(panel_id)
    if img is None:
        raise PoseError(f"{code} {panel_id} has no approved image to animate")
    path = store.fetch(img["object_key"], tmp / f"{panel_id}.img")
    data = path.read_bytes()
    return data, "image/png" if data[:4] == b"\x89PNG" else "image/jpeg"


def generate(conn, store, gemini, *, seq_path: Path, model: str, size: str, prices: ImagePrices,
             spend_limit: float, redo: list[int] | None = None, base: Path | None = None,
             out_root: Path = OUT_ROOT) -> tuple[list[FrameOutcome], Path]:
    """Draw the sequence's missing frames in order, each from the previous one. conn in autocommit mode."""
    seq = load_sequence(seq_path)
    out = out_root / seq["episode"] / f"{seq['panel']}_{seq['sequence']}"
    out.mkdir(parents=True, exist_ok=True)
    members = {m.slug: m for m in load_cast()}
    wanted = seq.get("cast") or []
    missing = [s for s in wanted if s not in members]
    if missing:
        raise PoseError(f"unknown cast {missing}; see assets/cast/cast.yaml")
    cast_refs = [(members[s].file.read_bytes(), "image/png") for s in wanted]
    cast_names = [members[s].name for s in wanted]
    per_request = estimate_cost(prices, size, reference_images=2 + len(wanted))
    redo = set(redo or [])
    outcomes: list[FrameOutcome] = []
    with tempfile.TemporaryDirectory(prefix="poses-") as tmpdir:
        if base is not None:
            data = base.read_bytes()
            panel = (data, "image/png" if data[:4] == b"\x89PNG" else "image/jpeg")
        else:
            panel = approved_panel(conn, store, seq["episode"], seq["panel"], Path(tmpdir))
        previous: tuple[bytes, str] | None = None
        for i, _frame in enumerate(seq["frames"]):
            path = out / f"{i:02d}.png"  # saved as returned; the name is fixed for the renderer
            redraw_from_here = any(r <= i for r in redo)  # a redrawn frame changes everything after it
            if path.exists() and not redraw_from_here:
                outcomes.append(FrameOutcome(i, skipped="already drawn", path=path))
                previous = (path.read_bytes(), "image/png")
                continue
            spent = total_spend(conn)
            if spent + per_request > spend_limit:
                outcomes.append(FrameOutcome(i, skipped=f"spend guard: ${spent:.2f} of ${spend_limit:.2f} used"))
                break
            prompt = frame_prompt(seq, i, cast_names)
            refs = [panel] + ([previous] if previous else []) + cast_refs
            try:
                res = gemini.generate_image(model, prompt, refs, prices=prices, aspect_ratio="9:16", image_size=size)
            except ProviderError as exc:
                _record(conn, seq, i, model, size, prompt, cost=exc.cost, outcome="failed", error=str(exc)[:1000])
                outcomes.append(FrameOutcome(i, cost=exc.cost, error=str(exc)))
                break  # later frames depend on this one
            path.write_bytes(res.image)
            sha = hashlib.sha256(res.image).hexdigest()
            _record(conn, seq, i, res.model, size, prompt, tin=res.input_tokens, tout=res.output_tokens,
                    cost=res.cost_usd, outcome="generated", sha=sha)
            outcomes.append(FrameOutcome(i, cost=res.cost_usd, path=path))
            previous = (res.image, res.mime_type)
    manifest = {
        "episode": seq["episode"], "panel": seq["panel"], "sequence": seq["sequence"],
        "duration": float(seq["duration"]),
        "frames": [{"file": f"{i:02d}.png", "at": float(f["at"]), "impact": bool(f.get("impact")),
                    "shake": float(f.get("shake", 0))} for i, f in enumerate(seq["frames"])],
        "circle": seq.get("circle"),
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return outcomes, out
