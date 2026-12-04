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
    tweens: 2                    # in-between poses drawn for each gap between key poses
    keys:
      - {at: 0.0, pose: "Flash pulls his fist back ..."}
      - {at: 0.8, pose: "...", impact: true}

Key poses are drawn first, each from the previous key (continuity). In-betweens are drawn last, each from the
two keys around it, so it lands between them instead of drifting. Files: k<N>.png and t<N>_<J>.png.
Every request is recorded in pose_frames and counts toward IMAGE_SPEND_LIMIT_USD with panel drawings.
Frames already drawn are kept; `redo` names frames to draw again (a redrawn key also redraws what depends on it).
"""
from __future__ import annotations

import hashlib
import json
import tempfile
import time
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
MAX_FRAMES = 32
RETRY_WAITS = (20, 45, 90)  # seconds between tries when Vertex says it's busy (HTTP 429)
PACE_SECONDS = 4           # pause between requests so a 25-frame sequence doesn't trip the rate limit
MIN_TWEEN_GAP = 0.15
FX_KINDS = {"burst", "impact", "lines", "focus"}  # render3d/src/kit/ComicFX.tsx
CAPTION_BAND = (1420, 1640)  # y range the captions use on full-frame panels (PoseShot CAPTION_Y 1500)  # seconds; shorter gaps between keys get no in-betweens

RULES = """Rules:
- Keep EVERYTHING the same as the previous frame except what this frame's pose says: the hallway, the camera \
angle, lens and framing, the lighting, the line work and colouring, every crowd member's position, face and \
clothes. This is one frame of an animation; it must cut smoothly against the previous frame.
- Every named character must match their official picture exactly: same face, hair, glasses, clothes and \
colours in every frame. Kristen is a Black teen girl (never a cat): curly puffs, round gold glasses, gold \
hoops, open brown jacket over a sage-green hoodie, charcoal jeans, cream sneakers.
- Original artwork in the same house style as the approved panel. Never draw a real actor's likeness, never \
copy a film frame or published comic panel. Costumes may carry the character's emblem as fans know it \
(drawn in our style); no publisher or film logos, title lettering or brand marks.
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
    for key in ("episode", "panel", "sequence", "duration", "keys"):
        if key not in data:
            raise PoseError(f"{path.name}: missing {key!r}")
    keys = data["keys"]
    times = [float(k["at"]) for k in keys]
    if not keys or times[0] != 0 or times != sorted(times) or len(set(times)) != len(times):
        raise PoseError(f"{path.name}: key times must start at 0 and increase")
    if times[-1] >= float(data["duration"]):
        raise PoseError(f"{path.name}: the last key starts after the panel ends")
    for fx in data.get("fx") or []:
        if fx.get("kind") not in FX_KINDS:
            raise PoseError(f"{path.name}: unknown effect {fx.get('kind')!r}; use one of {', '.join(sorted(FX_KINDS))}")
        if not 0 <= float(fx.get("at", -1)) < float(data["duration"]):
            raise PoseError(f"{path.name}: effect {fx['kind']} at {fx.get('at')} is outside the panel")
        if fx["kind"] == "burst" and not 1 <= len(str(fx.get("text", ""))) <= 8:
            raise PoseError(f"{path.name}: a burst needs a short word (1-8 letters), e.g. POW!")
        if fx["kind"] == "burst" and data.get("view") != "square":  # full-frame panels: captions at y 1440-1620
            top, bottom = float(fx["y"]) - float(fx["r"]), float(fx["y"]) + float(fx["r"])
            if bottom > CAPTION_BAND[0] and top < CAPTION_BAND[1]:
                raise PoseError(f"{path.name}: the {fx.get('text')} burst ({top:.0f}-{bottom:.0f}) touches the caption "
                                f"band ({CAPTION_BAND[0]}-{CAPTION_BAND[1]}); move it up")
    data["plan"] = plan(data)
    if len(data["plan"]) > MAX_FRAMES:
        raise PoseError(f"{path.name}: {len(data['plan'])} frames; at most {MAX_FRAMES} per sequence")
    return data


def plan(seq: dict) -> list[dict]:
    """Every frame to draw, in drawing order: keys first (k0, k1, ...), then in-betweens (t<gap>_<j>)."""
    keys = seq["keys"]
    n = int(seq.get("tweens", 0))
    frames = [{"id": f"k{i}", "kind": "key", "at": float(k["at"]), "pose": k["pose"], "index": i,
               "impact": bool(k.get("impact")), "shake": float(k.get("shake", 0))} for i, k in enumerate(keys)]
    for i in range(len(keys) - 1):
        a, b = float(keys[i]["at"]), float(keys[i + 1]["at"])
        if n <= 0 or b - a < MIN_TWEEN_GAP:
            continue
        for j in range(1, n + 1):
            frames.append({"id": f"t{i}_{j}", "kind": "tween", "at": round(a + (b - a) * j / (n + 1), 3),
                           "between": (i, i + 1), "fraction": j / (n + 1), "impact": False, "shake": 0.0})
    return frames


SCENE_CLOTHES = ("- Every named character keeps the face, hair and build from their official picture, but their clothes, "
                 "age and the setting are what THIS scene describes (a boxing outfit, a tuxedo, a costume), and stay "
                 "exactly the same in every frame of the scene. Never switch them back to the clothes in the official "
                 "picture, and never move the scene to another place.")


def _rules(seq: dict) -> str:
    """A new scene (style_only) dresses its characters for the scene; a panel keeps their official clothes.
    `official_clothes: true` keeps the official outfit in a new scene (Kristen's hook and close, Peter in his own
    clothes); `scene_clothes: true` lets a panel-based sequence keep the scene's clothes (a redraw anchored on a frame
    of that scene)."""
    if seq.get("official_clothes"):
        return RULES.replace("the hallway, ", "the setting, ")
    if not seq.get("style_only") and not seq.get("scene_clothes"):
        return RULES
    lines = [ln for ln in RULES.split("\n") if not ln.startswith("- Every named character must match")
             and not ln.startswith("colours in every frame") and not ln.startswith("hoops, open brown jacket")]
    lines = [ln.replace("the hallway, ", "the setting, ") for ln in lines]
    return "\n".join(lines[:2] + [SCENE_CLOTHES] + lines[2:])


DEFAULT_ANCHOR = ("Image 1 is the approved panel for this moment: it sets the house style, the hallway, the camera "
                  "and the crowd.")


STYLE_ANCHOR = ("Image 1 sets the house style only: its line work, inking, colouring, lighting and texture. "
                "Do not copy its scene, setting or people (the narrator in it is NOT in this scene); draw the scene "
                "described below in exactly that style.")


FIRST_FRAME_ANCHOR = ("Image 1 is the first frame of this scene: keep its setting, camera, lighting, characters, "
                      "clothes and house style in every frame.")


def _anchor(seq: dict, first: bool = True) -> str:
    """What image 1 is for: the approved panel by default, the house style only (`style_only: true`, for scenes
    with no approved panel such as Ranking entries), or the sequence's own description (`anchor:`)."""
    if seq.get("style_only"):  # after the first frame, the scene's own first frame is the anchor, not the style
        return (seq.get("anchor", STYLE_ANCHOR) if first else FIRST_FRAME_ANCHOR).strip()
    return seq.get("anchor", DEFAULT_ANCHOR).strip()


BLOCKING = ("Image {n} is a rough 3D blocking render of exactly this moment, made only to show the layout. Copy from "
            "it: how many people are in the frame, who stands where, which way each one faces, each body's pose "
            "(arms, legs, head, lean) and the camera angle and framing. Do NOT copy its look: no 3D shading, no "
            "plastic skin, no blank faces or blocky hair. Draw everyone in the hand-drawn comic style of image 1, "
            "with the faces, hair and clothes of their official pictures. It has no real setting (a plain floor and "
            "background, or placeholder walls): the setting, its colours and its details come only from image 1. Give nobody anything to hold "
            "unless this frame's pose says so.")


def _blocking_line(seq: dict, n: int) -> str:
    note = (seq.get("blocking_note") or "").strip()
    return BLOCKING.format(n=n) + (f" In the blocking render: {note}" if note else "")


def blocking_file(seq: dict, frame_id: str) -> Path | None:
    """The 3D blocking still for a frame (`blocking:` names the folder scripts/blocking.sh rendered), or None."""
    if not seq.get("blocking"):
        return None
    return REPO_ROOT / seq["blocking"] / f"{frame_id}.png"


def frame_prompt(seq: dict, frame: dict, cast_names: list[str]) -> str:
    keys = seq["keys"]
    blocked = bool(seq.get("blocking"))
    total = len(seq["plan"])
    if frame["kind"] == "tween":
        i, j = frame["between"]
        part = {0.3333: "one third", 0.6667: "two thirds", 0.5: "half"}.get(round(frame["fraction"], 4),
                                                                          f"{frame['fraction']:.0%}")
        images = [_anchor(seq, first=False),
                  "Image 2 is the key pose just before this frame.",
                  "Image 3 is the key pose just after this frame."]
        n = 4
        if blocked:
            images.append(_blocking_line(seq, n))
            n += 1
        for name in cast_names:
            images.append(f"Image {n} is the official look of {name}.")
            n += 1
        return "\n".join([
            f"Draw an in-between frame of a short stop-motion comic animation, 9:16 ({total} frames in all).",
            *images,
            f"The characters move from image 2 (\"{keys[i]['pose'].strip()}\") to image 3 "
            f"(\"{keys[j]['pose'].strip()}\"). Draw the pose exactly {part} of the way from image 2 to image 3: "
            "every body, arm, leg and head positioned between where it is in image 2 and image 3. Same scene, "
            "camera and crowd as images 2 and 3.",
            _rules(seq),
        ])
    first = frame["index"] == 0
    images = [_anchor(seq, first)]
    n = 2
    if not first:
        images.append(f"Image {n} is the previous key pose of this animation: continue from it.")
        n += 1
    if blocked:
        images.append(_blocking_line(seq, n))
        n += 1
    for name in cast_names:
        images.append(f"Image {n} is the official look of {name}.")
        n += 1
    base = "image 1" if first else "image 2"
    if first and seq.get("style_only"):
        change = f"Draw this new scene, as one full 9:16 picture, in the house style of image 1: {frame['pose'].strip()}"
    else:
        change = f"Redraw {base} with the same scene and camera, changing only this: {frame['pose'].strip()}"
    return "\n".join([
        f"Draw key pose {frame['index'] + 1} of {len(keys)} of a short stop-motion comic animation, 9:16.",
        *images,
        change,
        _rules(seq),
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


def _draw(gemini, model, prompt, refs, prices, size, sleep):
    """One drawing, paced, retried while Vertex is busy (a 429 is free: nothing was drawn)."""
    for wait in (*RETRY_WAITS, None):
        sleep(PACE_SECONDS)
        try:
            return gemini.generate_image(model, prompt, refs, prices=prices, aspect_ratio="9:16", image_size=size)
        except ProviderError as exc:
            if exc.kind != "transient" or wait is None:
                raise
            sleep(wait)
    raise AssertionError("unreachable")


def generate(conn, store, gemini, *, seq_path: Path, model: str, size: str, prices: ImagePrices,
             spend_limit: float, redo: list[str] | None = None, base: Path | None = None,
             out_root: Path = OUT_ROOT, sleep=time.sleep) -> tuple[list[FrameOutcome], Path]:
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
    for extra in seq.get("refs") or []:  # e.g. the narrator, who is not a panel cast member
        f = REPO_ROOT / extra["file"]
        if not f.is_file():
            raise PoseError(f"reference {extra['file']} not found")
        cast_refs.append((f.read_bytes(), "image/png"))
        cast_names.append(extra["name"])
    per_request = estimate_cost(prices, size, reference_images=3 + len(cast_refs) + (1 if seq.get("blocking") else 0))
    redo = set(redo or [])
    outcomes: list[FrameOutcome] = []
    with tempfile.TemporaryDirectory(prefix="poses-") as tmpdir:
        if base is None and seq.get("base"):  # e.g. the last frame of the previous action, for continuity
            base = REPO_ROOT / seq["base"]
            if not base.is_file():
                raise PoseError(f"base picture {seq['base']} not found (draw that sequence first)")
        if base is not None:
            data = base.read_bytes()
            panel = (data, "image/png" if data[:4] == b"\x89PNG" else "image/jpeg")
        else:
            panel = approved_panel(conn, store, seq["episode"], seq["panel"], Path(tmpdir))
        only = {r[:-1] for r in redo if r.endswith("!")}  # "k5!": redraw just this frame, keep its dependents
        redo = {r for r in redo if not r.endswith("!")}
        redo_keys = sorted(int(r[1:]) for r in redo if r.startswith("k"))
        first_redo_key = redo_keys[0] if redo_keys else None
        drawn: dict[str, tuple[bytes, str]] = {}
        stop = False
        for pos, fr in enumerate(seq["plan"]):
            path = out / f"{fr['id']}.png"
            if fr["kind"] == "key":
                again = fr["id"] in redo or (first_redo_key is not None and fr["index"] >= first_redo_key)
            else:
                i, j = fr["between"]
                again = fr["id"] in redo or any(f"k{x}" in redo for x in (i, j)) or (
                    first_redo_key is not None and j >= first_redo_key)
            again = again or fr["id"] in only
            if again and path.exists():  # a frame being redrawn never survives as its old version, even if Gemini refuses
                path.unlink()
            if path.exists() and not again:
                outcomes.append(FrameOutcome(pos, skipped=f"{fr['id']} already drawn", path=path))
                drawn[fr["id"]] = (path.read_bytes(), "image/png")
                continue
            if stop:
                outcomes.append(FrameOutcome(pos, skipped=f"{fr['id']} waits for an earlier frame"))
                continue
            spent = total_spend(conn)
            if spent + per_request > spend_limit:
                outcomes.append(FrameOutcome(pos, skipped=f"spend guard: ${spent:.2f} of ${spend_limit:.2f} used"))
                break
            anchor = panel
            if seq.get("style_only") and fr["id"] != "k0":
                if "k0" not in drawn:
                    outcomes.append(FrameOutcome(pos, skipped=f"{fr['id']}: the scene's first frame isn't drawn"))
                    continue
                anchor = drawn["k0"]  # a new scene: its own first frame anchors the rest, not the style picture
            if fr["kind"] == "key":
                prev = drawn.get(f"k{fr['index'] - 1}")
                refs = [anchor] + ([prev] if prev else []) + cast_refs
            else:
                i, j = fr["between"]
                if f"k{i}" not in drawn or f"k{j}" not in drawn:
                    outcomes.append(FrameOutcome(pos, skipped=f"{fr['id']}: its key poses aren't drawn"))
                    continue
                refs = [anchor, drawn[f"k{i}"], drawn[f"k{j}"]] + cast_refs
            block = blocking_file(seq, fr["id"])
            if block is not None:
                if not block.is_file():
                    outcomes.append(FrameOutcome(pos, error=f"{fr['id']}: blocking still {block} missing "
                                                             "(run scripts/blocking.sh first)"))
                    stop = stop or fr["kind"] == "key"
                    continue
                head = len(refs) - len(cast_refs)  # anchor and previous key (key) or anchor and both keys (tween)
                refs = refs[:head] + [(block.read_bytes(), "image/png")] + refs[head:]
            prompt = frame_prompt(seq, fr, cast_names)
            try:
                res = _draw(gemini, model, prompt, refs, prices, size, sleep)
            except ProviderError as exc:
                _record(conn, seq, pos, model, size, prompt, cost=exc.cost, outcome="failed", error=str(exc)[:1000])
                outcomes.append(FrameOutcome(pos, cost=exc.cost, error=f"{fr['id']}: {exc}"))
                stop = fr["kind"] == "key"  # later keys continue from this one; in-betweens can go on
                continue
            path.write_bytes(res.image)
            sha = hashlib.sha256(res.image).hexdigest()
            _record(conn, seq, pos, res.model, size, prompt, tin=res.input_tokens, tout=res.output_tokens,
                    cost=res.cost_usd, outcome="generated", sha=sha)
            outcomes.append(FrameOutcome(pos, cost=res.cost_usd, path=path))
            drawn[fr["id"]] = (res.image, res.mime_type)
    manifest = {  # frames that exist, in time order (what the renderer plays and the check compares)
        "episode": seq["episode"], "panel": seq["panel"], "sequence": seq["sequence"],
        "duration": float(seq["duration"]),
        "frames": [{"file": f"{f['id']}.png", "at": f["at"], "impact": f["impact"], "shake": f["shake"]}
                   for f in sorted(seq["plan"], key=lambda f: f["at"]) if (out / f"{f['id']}.png").exists()],
        "circle": seq.get("circle"),
        "fx": seq.get("fx") or [],  # comic effects layer (render3d/src/kit/ComicFX.tsx): bursts, lines, impact frame
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return outcomes, out


def check(conn, store, gemini, *, seq_path: Path, model: str, size: str, prices: ImagePrices, spend_limit: float,
          fix: bool = True, tries: int = 2, out_root: Path = OUT_ROOT, sleep=time.sleep):
    """Score every frame against its neighbours; redraw flagged frames (that frame only) up to `tries` times.
    Returns (scores, rounds, report_path). The first key is never redrawn automatically (all else came from it)."""
    from app.control.consistency import score, write_report

    seq = load_sequence(seq_path)
    out = out_root / seq["episode"] / f"{seq['panel']}_{seq['sequence']}"
    square = seq.get("view") == "square"
    manifest = json.loads((out / "manifest.json").read_text())
    scores = score(out, manifest["frames"], square=square)
    rounds: list[dict] = []
    for attempt in range(1, tries + 1):
        targets = [s.id for s in scores if s.flagged and s.id != "k0"]
        if not fix or not targets:
            break
        outcomes, _ = generate(conn, store, gemini, seq_path=seq_path, model=model, size=size, prices=prices,
                               spend_limit=spend_limit, redo=[f"{t}!" for t in targets], out_root=out_root,
                               sleep=sleep)
        cost = sum(o.cost for o in outcomes)
        manifest = json.loads((out / "manifest.json").read_text())
        scores = score(out, manifest["frames"], square=square)
        rounds.append({"try": attempt, "redrawn": targets, "cost": round(cost, 4),
                       "still_flagged": [s.id for s in scores if s.flagged]})
    return scores, rounds, write_report(out, scores, rounds)
