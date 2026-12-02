"""Agent 3 live animatic: approved panels + Kristen's narration + labels, cues and captions.

Inputs, all required before anything is paid for or drawn:
  * an approved image for every panel of the storyboard revision (`comic-spy images approve`),
  * Kristen's voice (`comic-spy voice approve`).

Steps (in the render service, which holds the Vertex key):
  1. Narration: each beat's voiceover is read in Kristen's voice. Every request is recorded in tts_requests
     with its cost, the audio is a write-once `narration` asset, and an identical line (same text, voice,
     model, style) is reused instead of paid for again. VOICE_SPEND_LIMIT_USD applies.
  2. Timing: each beat keeps its storyboard slot, stretched when the narration runs longer, so nothing is cut.
  3. Cues: where a beat's visual notes ask for an arrow, circle, outline or underline, Gemini looks at the
     approved panel and returns where the target is; storyboard highlight effects are used as given.
     A cue Gemini can't place is left out and logged, never guessed.
  4. FFmpeg: a slow push-in on each panel, a small "Illustrated reconstruction" corner tag on the screen,
     comic and reveal panels, cues and cue labels on their words, burned-in captions at the bottom, and the
     narration; captions are also written as WebVTT.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from app.config import REPO_ROOT, Settings
from app.contracts.assets import RenderChecks
from app.contracts.handoffs import Beat, Panel, Storyboard

WIDTH, HEIGHT, FPS = 1080, 1920, 30
PAD_AFTER_LINE = 0.35       # breath after each narrated beat
FINAL_HOLD = 1.0            # hold the last frame after the last word
CUE_HOLD = 2.5              # default cue duration (Format Playbook: about 2.5 s)
CAPTION_WORDS = 8          # words per caption card (at most two lines)
CAPTION_CHARS = 24         # characters per caption line at 56 px
LABEL_CHARS = 40           # characters per label line at 38 px
PARALLAX_START = 1.04      # every layer starts at this zoom, so there is margin to drift without edges showing
MID_FROM, MID_SPAN = 70, 50       # depth (0-255, after stretching) where the middle layer fades in
NEAR_FROM, NEAR_SPAN = 175, 45    # and where the near layer fades in
CUE_WORDS = re.compile(r"\b(arrow|circle|ring|outline|underline|highlight)", re.I)
RECON_PURPOSES = {"screen_setup", "comic_evidence", "comparison_reveal"}
FONTS = REPO_ROOT / "assets" / "fonts"
OVERLAYS = REPO_ROOT / "assets" / "overlays"   # same root as the pinned font, in the image and in a checkout


class LiveRenderError(RuntimeError):
    pass


@dataclass
class BeatAudio:
    beat_id: str
    wav: Path
    seconds: float
    text: str
    asset_key: str
    sha256: str


@dataclass
class Cue:
    beat_id: str
    kind: str                    # circle | arrow | outline | underline
    box: tuple[float, float, float, float]   # x, y, w, h normalized to the output frame
    start: float
    end: float
    label: str | None = None
    source: str = "gemini"


@dataclass(frozen=True)
class Motion:
    """How one panel moves when a motion plan is used (animation course practice; R1 and R2 in
    docs/plan/animation_course.md). Without a plan the renderer keeps its original constant-speed push-in."""
    move: str = "push_in"        # push_in | pull_out | parallax | hold | clip (a Veo clip plays instead)
    strength: str = "medium"     # gentle | medium | strong
    direction: str = "none"      # left | right | up | down | none: drift that follows the line of action
    ease: str = "ease_in_out"    # ease_in_out | ease_out | linear
    still_beat: float = 0.0      # seconds the panel holds still before the move starts
    settle: float = 0.5          # seconds the panel holds still after the move, before the cut
    cue_style: str = "snap"      # snap | draw: how this panel's arrows and circles arrive
    target: tuple[float, float] | None = None   # where an aimed move ends (push_in) or starts (pull_out), 0-1


MOTION_MOVES = ("push_in", "pull_out", "parallax", "hold", "clip")
MOTION_STRENGTHS = {"gentle": 0.03, "medium": 0.06, "strong": 0.10}      # push-in zoom added over the move
AIM_ZOOM = {"gentle": 0.15, "medium": 0.25, "strong": 0.40}               # zoom when the move travels to a target
LAYER_STRENGTH = {"gentle": 0.6, "medium": 1.0, "strong": 1.3}            # scales the parallax layer zooms
DRIFT = {"gentle": 0.35, "medium": 0.55, "strong": 0.75}                  # share of the zoom margin used to drift
MOTION_DIRECTIONS = ("left", "right", "up", "down", "none")
MOTION_EASES = ("ease_in_out", "ease_out", "linear")
CUE_STYLES = ("snap", "draw")


def ease_expr(motion: Motion, frames: int) -> str:
    """0 -> 1 over the moving part of the panel, as an FFmpeg expression of the output frame number `on`:
    still for `still_beat`, moving on an S-curve (or ease-out, or linear), then still for `settle`."""
    a = max(motion.still_beat, 0.0) * FPS
    z = max(motion.settle, 0.0) * FPS
    moving = frames - a - z
    if moving < 0.4 * frames:              # keep the move at least 40% of the panel
        scale = (0.6 * frames) / max(a + z, 1e-6)
        a, z = a * scale, z * scale
        moving = frames - a - z
    p = f"clip((on-{a:.2f})/{max(moving, 1.0):.2f},0,1)"
    if motion.ease == "linear":
        return p
    if motion.ease == "ease_out":
        return f"(1-(1-{p})*(1-{p}))"
    return f"({p})*({p})*(3-2*({p}))"


def _drift(direction: str) -> tuple[int, int]:
    return {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}.get(direction, (0, 0))


@dataclass
class Timeline:
    beats: dict[str, tuple[float, float]] = field(default_factory=dict)   # beat -> (start, end)
    panels: dict[str, tuple[float, float]] = field(default_factory=dict)  # panel -> (start, end)
    total: float = 0.0


# ---------------------------------------------------------------------------
# Timing and captions
# ---------------------------------------------------------------------------

def plan_timeline(sb: Storyboard, audio: dict[str, float]) -> Timeline:
    """Beats run in order; each keeps its storyboard length unless its narration needs longer."""
    order = [p.panel_id for p in sb.panels]
    beats = sorted(sb.beats, key=lambda b: (order.index(b.panel_id), b.short.start))
    missing = [p for p in order if not any(b.panel_id == p for b in beats)]
    if missing:
        raise LiveRenderError(f"panels without beats: {', '.join(missing)}")
    tl, t = Timeline(), 0.0
    for b in beats:
        slot = max(b.short.end - b.short.start, audio.get(b.beat_id, 0.0) + PAD_AFTER_LINE)
        tl.beats[b.beat_id] = (round(t, 3), round(t + slot, 3))
        t += slot
    last = beats[-1].beat_id
    tl.beats[last] = (tl.beats[last][0], round(t + FINAL_HOLD, 3))
    tl.total = round(t + FINAL_HOLD, 3)
    for pid in order:
        spans = [tl.beats[b.beat_id] for b in beats if b.panel_id == pid]
        tl.panels[pid] = (min(s for s, _ in spans), max(e for _, e in spans))
    return tl


def word_time(text: str, word: str | None, start: float, seconds: float) -> float | None:
    """When `word` is spoken, estimated from its position in the line (speech is close to even)."""
    if not word:
        return None
    words = re.findall(r"[\w'’-]+", text.lower())
    target = re.sub(r"[^\w'’-]", "", word.lower())
    for i, w in enumerate(words):
        if w == target or w.startswith(target):
            return round(start + seconds * i / max(len(words), 1), 3)
    return None


def wrap(text: str, width: int) -> list[str]:
    """Greedy word wrap; a word longer than the width gets its own line."""
    lines: list[str] = []
    for word in text.split():
        if lines and len(lines[-1]) + 1 + len(word) <= width:
            lines[-1] += " " + word
        else:
            lines.append(word)
    return lines


def wrap_label(text: str, width: int = LABEL_CHARS) -> list[str]:
    """Labels break at their ' · ' separators first, then by words."""
    out: list[str] = []
    for part in [p.strip() for p in text.split(" · ") if p.strip()]:
        if out and len(out[-1]) + 3 + len(part) <= width:
            out[-1] += " · " + part
        else:
            out += wrap(part, width)
    return out


def caption_cues(text: str, start: float, seconds: float, max_words: int = CAPTION_WORDS,
                 line_chars: int = CAPTION_CHARS) -> list[tuple[float, float, str]]:
    """Caption cards of at most two lines, timed by their share of the words. Lines are joined with
    newlines in the returned text (WebVTT shows them as two lines)."""
    words = text.split()
    if not words:
        return []
    chunks: list[list[str]] = [[]]
    for word in words:
        trial = chunks[-1] + [word]
        if chunks[-1] and (len(trial) > max_words or len(wrap(" ".join(trial), line_chars)) > 2):
            chunks.append([word])
        else:
            chunks[-1] = trial
    if len(chunks) > 1 and len(chunks[-1]) <= 2 and len(wrap(" ".join(chunks[-2] + chunks[-1]), line_chars)) <= 2:
        tail = chunks.pop()   # no one- or two-word orphan card when it fits on the card before
        chunks[-1] = chunks[-1] + tail
    cues, done, total = [], 0, len(words)
    for chunk in chunks:
        s = start + seconds * done / total
        done += len(chunk)
        e = start + seconds * done / total
        cues.append((round(s, 3), round(max(e, s + 0.4), 3), "\n".join(wrap(" ".join(chunk), line_chars))))
    return cues


def _vtt_time(t: float) -> str:
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h):02d}:{int(m):02d}:{s:06.3f}"


def write_vtt(path: Path, cues: list[tuple[float, float, str]]) -> Path:
    lines = ["WEBVTT", ""]
    for i, (s, e, text) in enumerate(cues, 1):
        lines += [str(i), f"{_vtt_time(s)} --> {_vtt_time(e)}", text, ""]
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# Cues
# ---------------------------------------------------------------------------

CUE_PROMPT = """This image is panel {panel} of a vertical Comic Spy Short. The editor's visual note for this moment:
"{note}"
The narration for this moment: "{line}"

If the note asks for an arrow, circle, outline or underline, find what it should point at in THIS image.
Return JSON only: {{"cues": [{{"cue": "circle" | "arrow" | "outline" | "underline",
  "target": "what it points at, a few words",
  "box_2d": [ymin, xmin, ymax, xmax] as integers 0-1000 relative to this image,
  "anchor_word": "the narration word it should appear on, copied from the narration, or null",
  "label": "a bold on-screen label of at most 3 words that the note names for this cue, or null"}}]}}
At most 2 cues. If the note asks for none, or the target is not visible in this image, return {{"cues": []}}."""


def wants_cue(beat: Beat) -> bool:
    return bool(beat.graphic_instructions and CUE_WORDS.search(beat.graphic_instructions))


def parse_cues(data: dict, beat: Beat, line_start: float, line_seconds: float, beat_end: float) -> list[Cue]:
    out = []
    for c in (data.get("cues") or [])[:2]:
        kind = str(c.get("cue", "")).lower()
        box = c.get("box_2d")
        if kind not in ("circle", "arrow", "outline", "underline") or not isinstance(box, list) or len(box) != 4:
            continue
        try:
            ymin, xmin, ymax, xmax = (min(max(float(v), 0.0), 1000.0) / 1000 for v in box)
        except (TypeError, ValueError):
            continue
        if xmax - xmin < 0.01 or ymax - ymin < 0.01:
            continue
        start = word_time(beat.voiceover, c.get("anchor_word"), line_start, line_seconds) or line_start + 0.2
        end = min(start + CUE_HOLD, beat_end)
        label = (c.get("label") or "").strip() or None
        if label and len(label.split()) > 3:
            label = None
        out.append(Cue(beat.beat_id, kind, (xmin, ymin, xmax - xmin, ymax - ymin), start, max(end, start + 0.5),
                       label))
    return out


def storyboard_cues(beat: Beat) -> list[Cue]:
    out = []
    for e in beat.effects:
        if getattr(e, "effect", None) == "highlight" and e.target.space == "output":
            kind = e.cue_type if e.cue_type in ("circle", "arrow", "outline", "underline") else "outline"
            out.append(Cue(beat.beat_id, kind, (e.target.x, e.target.y, e.target.w, e.target.h),
                           e.short.start, e.short.end, None, "storyboard"))
    return out


# ---------------------------------------------------------------------------
# FFmpeg
# ---------------------------------------------------------------------------

def _text_file(workdir: Path, n: list[int], text: str) -> str:
    n[0] += 1
    path = workdir / f"text_{n[0]:03d}.txt"
    path.write_text(text, encoding="utf-8")
    return str(path)


def _between(s: float, e: float) -> str:
    return f"enable='between(t,{s:.3f},{e:.3f})'"


def reconstruction_tag(panel: Panel) -> str | None:
    if panel.purpose not in RECON_PURPOSES:
        return None
    return (panel.reconstruction_label or "Illustrated reconstruction").strip() or None


def segment_filter(purpose: str, frames: int, layered: bool, motion: Motion | None = None) -> str:
    """The motion for one panel: a slow push-in, or 2.5D parallax when it has depth layers (inputs 0 = panel,
    1 = middle layer, 2 = near layer). The layers start aligned (same zoom, centred) and then move apart: the
    background zooms least and drifts one way, the nearest layer zooms most and drifts the other.
    With a Motion (practice runs), the move eases in and out, can wait and settle, and drifts its way."""
    reveal = purpose == "comparison_reveal"
    cover = "scale=1350:2400:force_original_aspect_ratio=increase,crop=1350:2400"
    if motion is not None:
        return _planned_filter(cover, frames, layered, motion)
    if not layered:
        push = 0.08 if reveal else 0.04
        return (f"[0:v]{cover},zoompan=z='1+{push}*on/{frames}':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
                f":s={WIDTH}x{HEIGHT}:fps={FPS},setsar=1,format=yuv420p[v]")
    zoom = {"bg": 0.02, "mid": 0.05, "fg": 0.10 if reveal else 0.08}
    pan = {"bg": -0.6, "mid": 0.0, "fg": 0.6}
    parts = []
    for tag, idx, pre, fmt in (("bg", 0, cover + ",", "yuv420p"), ("mid", 1, "format=rgba,", "rgba"),
                               ("fg", 2, "format=rgba,", "rgba")):
        parts.append(f"[{idx}:v]{pre}zoompan=z='{PARALLAX_START}+{zoom[tag]}*on/{frames}':d=1"
                     f":x='(iw-iw/zoom)/2*(1+{pan[tag]}*on/{frames})':y='(ih-ih/zoom)/2'"
                     f":s={WIDTH}x{HEIGHT}:fps={FPS},format={fmt}[{tag}]")
    parts.append("[bg][mid]overlay=0:0[bm];[bm][fg]overlay=0:0,setsar=1,format=yuv420p[v]")
    return ";".join(parts)


HI_COVER = "scale=2700:4800:force_original_aspect_ratio=increase,crop=2700:4800"   # 2x: less zoom shimmer


def _planned_filter(cover: str, frames: int, layered: bool, m: Motion) -> str:
    """zoompan rounds to whole pixels, which shows as a slight shimmer during slow moves (C-M3-05); working at
    twice the size cuts it by about 60% (measured on a 3 s push-in: frame-to-frame zig-zag 0.41 -> 0.17)."""
    cover = HI_COVER
    e = ease_expr(m, frames)
    dx, dy = _drift(m.direction)
    d = DRIFT.get(m.strength, 0.55)
    if m.move in ("push_in", "pull_out") and (m.target or m.move == "pull_out") and not (
            layered and m.move == "parallax"):
        # Aimed move: travel from the whole panel to the target (push_in) or from the target out (pull_out).
        tx, ty = m.target or (0.5, 0.5)
        zmax = AIM_ZOOM.get(m.strength, 0.25) if m.target else MOTION_STRENGTHS.get(m.strength, 0.06)
        k = e if m.move == "push_in" else f"(1-{e})"
        cx, cy = f"(0.5+{tx - 0.5:.4f}*{k})", f"(0.5+{ty - 0.5:.4f}*{k})"
        return (f"[0:v]{cover},zoompan=z='1+{zmax}*{k}':d=1"
                f":x='clip(iw*{cx}-iw/zoom/2,0,iw-iw/zoom)':y='clip(ih*{cy}-ih/zoom/2,0,ih-ih/zoom)'"
                f":s={WIDTH}x{HEIGHT}:fps={FPS},setsar=1,format=yuv420p[v]")
    if not layered or m.move != "parallax":
        push = 0.0 if m.move == "hold" else MOTION_STRENGTHS.get(m.strength, 0.06)
        x = f"(iw-iw/zoom)/2*(1+{dx * d:.2f}*{e})"
        y = f"(ih-ih/zoom)/2*(1+{dy * d:.2f}*{e})"
        return (f"[0:v]{cover},zoompan=z='1+{push}*{e}':d=1:x='{x}':y='{y}'"
                f":s={WIDTH}x{HEIGHT}:fps={FPS},setsar=1,format=yuv420p[v]")
    k = LAYER_STRENGTH.get(m.strength, 1.0)
    zoom = {"bg": 0.02 * k, "mid": 0.05 * k, "fg": 0.09 * k}
    sx, sy = (dx, dy) if (dx or dy) else (0, 0)
    pan = {"bg": -0.6, "mid": 0.0, "fg": 0.6}
    parts = []
    layer = "scale=2700:4800,format=rgba,"
    for tag, idx, pre, fmt in (("bg", 0, cover + ",", "yuv420p"), ("mid", 1, layer, "rgba"),
                               ("fg", 2, layer, "rgba")):
        parts.append(f"[{idx}:v]{pre}zoompan=z='{PARALLAX_START}+{zoom[tag]:.4f}*{e}':d=1"
                     f":x='(iw-iw/zoom)/2*(1+{pan[tag] * sx:.2f}*{e})':y='(ih-ih/zoom)/2*(1+{pan[tag] * sy:.2f}*{e})'"
                     f":s={WIDTH}x{HEIGHT}:fps={FPS},format={fmt}[{tag}]")
    parts.append("[bg][mid]overlay=0:0[bm];[bm][fg]overlay=0:0,setsar=1,format=yuv420p[v]")
    return ";".join(parts)


def cue_scale_expr(start: float, style: str) -> str:
    """Size factor over time for a cue that settles in (R2): snap = 60% -> 110% -> 100% in 0.2 s (one small
    overshoot); draw = 85% -> 100% easing out over 0.35 s. Evaluated per frame by the scale filter (`t`)."""
    s = f"{start:.3f}"
    if style == "draw":
        u = f"(t-{s})/0.35"
        return f"if(lt(t,{s}),0.85,if(lt(t,{s}+0.35),0.85+0.15*(1-(1-{u})*(1-{u})),1))"
    return (f"if(lt(t,{s}),0.6,if(lt(t,{s}+0.12),0.6+0.5*(t-{s})/0.12,"
            f"if(lt(t,{s}+0.2),1.1-0.1*(t-{s}-0.12)/0.08,1)))")


def clip_filter(seconds: float, clip_seconds: float) -> str:
    """An animated clip fills the panel's time: scaled to cover 1080x1920, slowed down (never sped up) when the
    panel is longer than the clip, and its last frame held if anything is still missing."""
    stretch = max(seconds / clip_seconds, 1.0) if clip_seconds > 0 else 1.0
    return (f"[0:v]scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,crop={WIDTH}:{HEIGHT},"
            f"setpts=PTS*{stretch:.4f},fps={FPS},tpad=stop_mode=clone:stop_duration=2,setsar=1,format=yuv420p[v]")


def media_seconds(settings: Settings, path: Path) -> float:
    out = subprocess.run([settings.ffprobe_bin, "-v", "error", "-show_entries", "format=duration", "-of",
                          "default=nw=1:nk=1", str(path)], capture_output=True, text=True)
    try:
        return float(out.stdout.strip())
    except ValueError:
        raise LiveRenderError(f"can't read the length of {path.name}") from None


def render_segment(settings: Settings, panel: Path, purpose: str, seconds: float, out: Path,
                   layers: tuple[Path, Path] | None = None, clip: Path | None = None,
                   motion: Motion | None = None, comic_path=None) -> Path:
    """One panel's moving picture, rendered on its own so only one panel's frames are in memory at a time:
    an animated clip, 2.5D parallax layers, or a slow push-in."""
    frames = max(int(round(seconds * FPS)), 1)
    loop = ["-loop", "1", "-framerate", str(FPS), "-t", f"{seconds:.3f}"]
    if clip is not None:
        if comic_path is not None:
            from app.workers.comic import clip_camera_filter

            graph = clip_camera_filter(comic_path, seconds, media_seconds(settings, clip))
        else:
            graph = clip_filter(seconds, media_seconds(settings, clip))
        args = [settings.ffmpeg_bin, "-y", "-v", "error", "-i", str(clip),
                "-filter_complex", graph, "-map", "[v]",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-pix_fmt", "yuv420p", "-an",
                "-frames:v", str(frames), str(out)]
        result = subprocess.run(args, capture_output=True, text=True)
        if result.returncode != 0:
            raise LiveRenderError(f"clip segment failed (exit {result.returncode}): {result.stderr.strip()[-600:]}")
        return out
    args = [settings.ffmpeg_bin, "-y", "-v", "error"] + loop + ["-i", str(panel)]
    for layer in layers or ():
        args += loop + ["-i", str(layer)]
    graph = (comic_camera_filter(comic_path) if comic_path is not None
             else segment_filter(purpose, frames, layers is not None, motion))
    args += ["-filter_complex", graph, "-map", "[v]",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-pix_fmt", "yuv420p", "-an",
             "-frames:v", str(frames), str(out)]
    result = subprocess.run(args, capture_output=True, text=True)
    if result.returncode != 0:
        raise LiveRenderError(f"panel motion failed (exit {result.returncode}): "
                              f"{result.stderr.strip()[-600:] or 'no message (out of memory?)'}")
    return out


def build_command(settings: Settings, sb: Storyboard, segments: dict[str, Path], tl: Timeline,
                  narration: list[tuple[Path, float]], cues: list[Cue], captions: list[tuple[float, float, str]],
                  workdir: Path, media: Path, cue_styles: dict[str, str] | None = None,
                  comic: "ComicRender | None" = None) -> list[str]:
    """Joins the per-panel segments and adds cues, the corner tag, captions and narration in one pass.
    With cue_styles (beat -> snap | draw; practice runs) rings and arrows settle in and fade out (R2)."""
    font = str(settings.render_font_file)
    args = [settings.ffmpeg_bin, "-y", "-v", "error"]
    filters: list[str] = []
    order = [p.panel_id for p in sb.panels]
    for i, pid in enumerate(order):
        args += ["-i", str(segments[pid])]
        border = f",{comic_border()}" if comic else ""
        filters.append(f"[{i}:v]setsar=1,format=yuv420p{border}[p{i}]")
    n = len(order)
    if comic:   # comic transitions: each panel arrives on time; the one before it was rendered a little longer
        prev = "p0"
        for k in range(1, n):
            name, dur = comic.transitions[k]
            filters.append(f"[{prev}][p{k}]xfade=transition={name}:duration={dur}:"
                           f"offset={tl.panels[order[k]][0]:.3f}[x{k}]")
            prev = f"x{k}"
        filters.append(f"[{prev}]null[base]")
    else:
        filters.append("".join(f"[p{i}]" for i in range(len(order))) + f"concat=n={len(order)}:v=1:a=0[base]")
    cur, n_in, n_txt, step = "base", n, [0], [0]

    def chain(expr: str) -> None:
        nonlocal cur
        step[0] += 1
        nxt = f"s{step[0]}"
        filters.append(f"[{cur}]{expr}[{nxt}]")
        cur = nxt

    # Cues: rings and arrows are overlay images, outlines and underlines are boxes.
    for cue in cues:
        x, y, w, h = cue.box[0] * WIDTH, cue.box[1] * HEIGHT, cue.box[2] * WIDTH, cue.box[3] * HEIGHT
        when = _between(cue.start, cue.end)
        style = (cue_styles or {}).get(cue.beat_id)
        if cue.kind in ("circle", "arrow") and style in CUE_STYLES:
            if cue.kind == "circle":
                bw, bh = max(int(w * 1.35), 120), max(int(h * 1.35), 120)
                cx, cy, png, scale = int(x + w / 2), int(y + h / 2), "ring.png", f"{bw}*S:{bh}*S"
            else:
                cx, cy, png, scale = int(x + w * 0.3), int(y + h * 0.3), "arrow.png", "iw*S:ih*S"
            sz = cue_scale_expr(cue.start, style)   # quoted below: commas stay inside the expression
            sw, sh = (f"'{part.replace('S', f'({sz})')}'" for part in scale.split(":"))
            fade_in = 0.12 if style == "snap" else 0.3
            out_at = max(cue.end - 0.15, cue.start + fade_in)
            args += ["-loop", "1", "-framerate", str(FPS), "-t", f"{tl.total:.3f}", "-i", str(OVERLAYS / png)]
            filters.append(f"[{n_in}:v]format=rgba,scale=w={sw}:h={sh}:eval=frame,"
                           f"fade=t=in:st={cue.start:.3f}:d={fade_in}:alpha=1,"
                           f"fade=t=out:st={out_at:.3f}:d=0.15:alpha=1[o{n_in}]")
            step[0] += 1
            filters.append(f"[{cur}][o{n_in}]overlay=x={cx}-w/2:y={cy}-h/2:eval=frame:{when}[s{step[0]}]")
            cur, n_in = f"s{step[0]}", n_in + 1
        elif cue.kind == "circle":
            rw, rh = max(int(w * 1.35), 120), max(int(h * 1.35), 120)
            rx, ry = int(x + w / 2 - rw / 2), int(y + h / 2 - rh / 2)
            args += ["-loop", "1", "-framerate", str(FPS), "-t", f"{tl.total:.3f}", "-i", str(OVERLAYS / "ring.png")]
            filters.append(f"[{n_in}:v]scale={rw}:{rh},format=rgba[o{n_in}]")
            step[0] += 1
            filters.append(f"[{cur}][o{n_in}]overlay={rx}:{ry}:{when}[s{step[0]}]")
            cur, n_in = f"s{step[0]}", n_in + 1
        elif cue.kind == "arrow":
            tip_x, tip_y = int(x + w * 0.3), int(y + h * 0.3)
            args += ["-loop", "1", "-framerate", str(FPS), "-t", f"{tl.total:.3f}", "-i", str(OVERLAYS / "arrow.png")]
            filters.append(f"[{n_in}:v]format=rgba[o{n_in}]")
            step[0] += 1
            filters.append(f"[{cur}][o{n_in}]overlay={max(tip_x - 250, 0)}:{max(tip_y - 250, 0)}:{when}"
                           f"[s{step[0]}]")
            cur, n_in = f"s{step[0]}", n_in + 1
        elif cue.kind == "outline":
            chain(f"drawbox=x={int(x)}:y={int(y)}:w={int(w)}:h={int(h)}:color=0xeb2828:t=10:{when}")
        else:  # underline
            chain(f"drawbox=x={int(x)}:y={int(y + h - 6)}:w={int(w)}:h=12:color=0xeb2828:t=fill:{when}")
        if cue.label:
            ly = min(int(y + h + 30), int(HEIGHT * 0.62))
            # With a cue style (practice runs) the label fades in just after its cue arrives and out with it.
            fade = ""
            if style in CUE_STYLES:
                a, b = cue.start + 0.08, max(cue.end - 0.15, cue.start + 0.3)
                fade = f":alpha='if(lt(t,{a:.3f}),0,if(lt(t,{b:.3f}),min(1,(t-{a:.3f})/0.15),max(0,({b:.3f}+0.15-t)/0.15)))'"
            chain(f"drawtext=fontfile={font}:textfile={_text_file(workdir, n_txt, cue.label.upper())}:"
                  f"fontsize=84:fontcolor=white:box=1:boxcolor=0xeb2828:boxborderw=18:"
                  f"x=(w-text_w)/2:y={ly}{fade}:{when}")

    # A small "Illustrated reconstruction" tag in the top-left corner of the screen, comic and reveal panels
    # (owner's choice 2026-11-21: no big source labels; the narration names the film and the comic).
    for panel in sb.panels:
        tag = reconstruction_tag(panel)
        if tag:
            s, e = tl.panels[panel.panel_id]
            chain(f"drawtext=fontfile={font}:textfile={_text_file(workdir, n_txt, tag)}:fontsize=30:"
                  f"fontcolor=white:box=1:boxcolor=black@0.55:boxborderw=10:x=40:y=96:{_between(s, e)}")

    # Comic effects (speed lines, impact bursts, sound words) over the picture, under the captions.
    if comic and comic.effects:
        fx_args, prep, over = comic_effect_filters(comic.effects, n_in, OVERLAYS, workdir, settings.ffmpeg_bin,
                                                   FONTS / "Bangers-Regular.ttf", tl.total)
        args += fx_args
        filters += prep
        for expr in over:
            label, rest = expr.split("]", 1)
            step[0] += 1
            filters.append(f"[{cur}]{label}]{rest}[s{step[0]}]")
            cur = f"s{step[0]}"
        n_in += len(comic.effects)

    # Burned-in captions, above the bottom 20% that YouTube's buttons cover (comic narration boxes in comic mode).
    for s, e, text in captions:
        for k, line in enumerate(text.split("\n")):
            if comic:
                for expr in comic_caption_filters(FONTS / "ComicNeue-Bold.ttf",
                                                  _text_file(workdir, n_txt, line.upper()), 1330 + 92 * k,
                                                  _between(s, e)):
                    chain(expr)
                continue
            chain(f"drawtext=fontfile={font}:textfile={_text_file(workdir, n_txt, line)}:fontsize=56:"
                  f"fontcolor=white:box=1:boxcolor=black@0.55:boxborderw=14:x=(w-text_w)/2:y={1330 + 84 * k}:"
                  f"{_between(s, e)}")

    # Narration: each beat's line starts at its beat.
    for k, (wav, start) in enumerate(narration):
        args += ["-i", str(wav)]
        ms = int(round(start * 1000))
        filters.append(f"[{n_in + k}:a]aresample=48000,adelay={ms}|{ms}[a{k}]")
    mix = "".join(f"[a{k}]" for k in range(len(narration)))
    filters.append(f"{mix}amix=inputs={len(narration)}:normalize=0:dropout_transition=0,"
                   f"apad=whole_dur={tl.total:.3f},atrim=0:{tl.total:.3f}[aout]")
    args += ["-filter_complex", ";".join(filters), "-map", f"[{cur}]", "-map", "[aout]",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-movflags", "+faststart",
             "-t", f"{tl.total:.3f}", str(media)]
    return args


def make_layers(settings: Settings, panel: Path, depth: Path, workdir: Path, pid: str) -> tuple[Path, Path]:
    """Cut a panel into a middle and a near layer (RGBA PNGs) by its depth map, once, before the render.
    The depth map is stretched to its full range first, so a map that uses only part of the grey scale works."""
    mid, fg = workdir / f"layer_{pid}_mid.png", workdir / f"layer_{pid}_fg.png"
    size = "scale=1350:2400:force_original_aspect_ratio=increase,crop=1350:2400"
    graph = (f"[0:v]{size},format=rgba,split=2[c1][c2];"
             f"[1:v]{size},normalize=blackpt=black:whitept=white:smoothing=0,format=gray,split=2[d1][d2];"
             f"[d1]lut=y='clip((val-{MID_FROM})*255/{MID_SPAN},0,255)',gblur=sigma=4[m1];"
             f"[d2]lut=y='clip((val-{NEAR_FROM})*255/{NEAR_SPAN},0,255)',gblur=sigma=4[m2];"
             f"[c1][m1]alphamerge[mid];[c2][m2]alphamerge[fg]")
    result = subprocess.run([settings.ffmpeg_bin, "-y", "-v", "error", "-i", str(panel), "-i", str(depth),
                             "-filter_complex", graph, "-map", "[mid]", "-frames:v", "1", str(mid),
                             "-map", "[fg]", "-frames:v", "1", str(fg)], capture_output=True, text=True)
    if result.returncode != 0:
        raise LiveRenderError(f"depth layers for {pid} failed: {result.stderr.strip()[-400:]}")
    return mid, fg


def render_animatic(settings: Settings, sb: Storyboard, panels: dict[str, Path], audio: list[BeatAudio],
                    cues: list[Cue], workdir: Path, name: str = "animatic",
                    depths: dict[str, Path] | None = None,
                    clips: dict[str, Path] | None = None,
                    motions: dict[str, Motion] | None = None,
                    comic: dict | None = None) -> tuple[Path, Path, RenderChecks, Timeline]:
    """`comic` (practice runs): panel -> ComicPanel whose beats carry `on_words`; turns on word-timed camera
    moves, comic effects and sound words, comic narration boxes, panel borders and transitions."""
    from app.workers.render import probe

    for needed in (settings.render_font_file, OVERLAYS / "ring.png", OVERLAYS / "arrow.png"):
        if not needed.exists():
            raise LiveRenderError(f"render asset missing: {needed}")
    by_beat = {a.beat_id: a for a in audio}
    tl = plan_timeline(sb, {a.beat_id: a.seconds for a in audio})
    captions: list[tuple[float, float, str]] = []
    narration = []
    for b in sb.beats:
        a = by_beat.get(b.beat_id)
        if a is None:
            continue
        start = tl.beats[b.beat_id][0]
        narration.append((a.wav, start))
        captions += caption_cues(a.text, start, a.seconds)
    if not narration:
        raise LiveRenderError("no narration to render")
    media, vtt = workdir / f"{name}.mp4", workdir / f"{name}.vtt"
    write_vtt(vtt, sorted(captions))
    clips = clips or {}
    layers = {pid: make_layers(settings, panels[pid], d, workdir, pid) for pid, d in (depths or {}).items()
              if pid in panels and pid not in clips}
    segments = {}
    comic_render = prepare_comic(sb, tl, audio, comic) if comic else None
    for k, p in enumerate(sb.panels):
        start, end = tl.panels[p.panel_id]
        tail = comic_render.transitions[k + 1][1] if comic_render and k + 1 < len(sb.panels) else 0.0
        path = comic_render.paths.get(p.panel_id) if comic_render else None
        segments[p.panel_id] = render_segment(settings, panels[p.panel_id], p.purpose, end - start + tail,
                                              workdir / f"segment_{p.panel_id}.mp4", layers.get(p.panel_id),
                                              clips.get(p.panel_id), (motions or {}).get(p.panel_id), path)
    if comic_render:
        cues = [move_cue(c, comic_render, tl, sb) for c in cues]
    cue_styles = {b.beat_id: "snap" for b in sb.beats} if comic_render else None
    if motions:
        panel_of = {b.beat_id: b.panel_id for b in sb.beats}
        cue_styles = {b: motions[pid].cue_style for b, pid in panel_of.items() if pid in motions}
    args = build_command(settings, sb, segments, tl, narration, cues, sorted(captions), workdir, media, cue_styles,
                         comic_render)
    result = subprocess.run(args, capture_output=True, text=True)
    if result.returncode != 0:
        raise LiveRenderError(f"ffmpeg failed (exit {result.returncode}): "
                              f"{result.stderr.strip()[-800:] or 'no message (out of memory?)'}")
    return media, vtt, probe(settings, media, vtt), tl


# ---------------------------------------------------------------------------
# Database and providers (used by the animatic stage)
# ---------------------------------------------------------------------------

@dataclass
class ComicRender:
    transitions: list[tuple[str, float]]     # per panel, the transition into it (index 0 unused)
    paths: dict                              # panel -> comic.CameraPath
    effects: list                            # comic.Effect, absolute times


def prepare_comic(sb: Storyboard, tl: Timeline, audio: list[BeatAudio], plan: dict) -> ComicRender:
    """Resolve each shot beat's phrase to a time, build the camera paths and the effects."""
    from app.workers import comic as cm

    by_beat = {a.beat_id: a for a in audio}
    transitions, paths, effects = [("fade", 0.0)], {}, []
    for k, p in enumerate(sb.panels):
        cp = plan.get(p.panel_id) or cm.ComicPanel()
        if k:
            transitions.append(cm.transition(cp.transition_in))
        start, end = tl.panels[p.panel_id]
        lines = [(by_beat[b.beat_id].text, tl.beats[b.beat_id][0], by_beat[b.beat_id].seconds)
                 for b in sb.beats if b.panel_id == p.panel_id and b.beat_id in by_beat]
        n = max(len(cp.beats), 1)
        resolved = tuple(
            cm.ShotBeat(cm.resolve_at(getattr(b, "on_words", ""), lines, start, end - start,
                                      (end - start) * i / n), b.camera, b.target, b.strength, b.effect, b.sound_word)
            for i, b in enumerate(cp.beats))
        cp = cm.ComicPanel(resolved, cp.transition_in)
        paths[p.panel_id] = cm.camera_path(cp, end - start)
        effects += cm.effects_for(cp, paths[p.panel_id], start, end)
    return ComicRender(transitions, paths, effects)


def move_cue(cue: Cue, render: ComicRender, tl: Timeline, sb: Storyboard) -> Cue:
    """Keep a cue on its subject while the comic camera moves: place it where the camera has settled."""
    from app.workers import comic as cm

    pid = next(b.panel_id for b in sb.beats if b.beat_id == cue.beat_id)
    path = render.paths.get(pid)
    if path is None:
        return cue
    z, cx, cy = path.state_at(cue.start - tl.panels[pid][0] + 1.0)
    w = 1 / z
    left = min(max(cx - w / 2, 0.0), 1 - w)
    top = min(max(cy - w / 2, 0.0), 1 - w)
    x, y, bw, bh = cue.box
    nx, ny = (x - left) / w, (y - top) / w
    nw, nh = min(bw / w, 0.9), min(bh / w, 0.6)
    nx, ny = min(max(nx, 0.02), 0.98 - nw), min(max(ny, 0.05), 0.65 - nh)
    del cm
    # The cue was placed for the camera at rest; when the camera moves on, the cue leaves.
    p0 = tl.panels[pid][0]
    later = [p0 + st.start for st in path.steps if p0 + st.start > cue.start + 1.0]
    end = min([cue.end] + later)
    return Cue(cue.beat_id, cue.kind, (round(nx, 4), round(ny, 4), round(nw, 4), round(nh, 4)), cue.start, end,
               cue.label, cue.source)


def comic_camera_filter(path) -> str:
    from app.workers.comic import camera_filter

    return camera_filter(path)


def comic_border() -> str:
    from app.workers.comic import border_filter

    return border_filter()


def comic_effect_filters(*a, **kw):
    from app.workers.comic import effect_filters

    return effect_filters(*a, **kw)


def comic_caption_filters(*a, **kw):
    from app.workers.comic import caption_filters

    return caption_filters(*a, **kw)


def approved_panels(conn, storyboard_revision_id: int, sb: Storyboard) -> dict[str, tuple[str, str, str]]:
    """panel -> (asset_key, sha256, object_key) of the approved, production-cleared image (carried over from
    an earlier revision when the panel's art direction is unchanged)."""
    from app.control.images import approved_images

    return {pid: (a["asset_key"], a["sha256"], a["object_key"])
            for pid, a in approved_images(conn, storyboard_revision_id, sb).items()}


def narration_key(text: str, voice: dict) -> str:
    return hashlib.sha256(f"{voice['model']}\n{voice['voice']}\n{voice['style']}\n{text}".encode()).hexdigest()[:12]


def narrate(ctx, gemini, sb: Storyboard, voice: dict, *, prices, spend_limit: float) -> tuple[list[BeatAudio], float, int]:
    """Read each beat in Kristen's voice, reusing identical lines. Returns (audio, cost, provider calls).
    Records commit as they happen (the worker connection is in autocommit), so paid requests stay recorded."""
    from app.adapters.http import ProviderError
    from app.adapters.storage import sha256_file
    from app.control.voice import estimate_cost, total_spend
    from app.workers.base import Blocked, TransientError, verify_object

    out, cost, calls = [], 0.0, 0
    for b in sb.beats:
        text = b.voiceover.strip()
        if not text:
            continue
        digest = narration_key(text, voice)
        asset_key = f"{ctx.claim.episode_code}-NARR-{b.beat_id}-{digest}"
        row = ctx.conn.execute("""SELECT a.sha256, a.object_key, t.seconds FROM assets a
                                  JOIN tts_requests t ON t.asset_id = a.id WHERE a.asset_key = %s""",
                               (asset_key,)).fetchone()
        if row:
            wav = verify_object(ctx, row[1], row[0])
            out.append(BeatAudio(b.beat_id, wav, float(row[2]), text, asset_key, row[0]))
            continue
        spent = total_spend(ctx.conn)
        if spent + estimate_cost(prices, text) > spend_limit:
            raise Blocked("operator", f"voice spend guard: ${spent:.2f} of VOICE_SPEND_LIMIT_USD=${spend_limit:.2f} "
                                      "used", provider_calls=calls, cost=cost)
        calls += 1
        try:
            res = gemini.speak(voice["model"], text, voice["voice"], voice["style"], prices=prices)
        except ProviderError as exc:
            cost += exc.cost
            ctx.conn.execute("""INSERT INTO tts_requests (purpose, episode_id, voice_name, model, style, text,
                                    est_cost_usd, outcome, error)
                                VALUES ('narration', %s, %s, %s, %s, %s, %s, 'failed', %s)""",
                             (ctx.claim.episode_id, voice["voice"], voice["model"], voice["style"], text, exc.cost,
                              str(exc)[:1000]))
            if exc.kind == "transient":
                raise TransientError(f"narration {b.beat_id}: {exc}") from None
            raise Blocked("operator", f"narration {b.beat_id}: {exc}", provider_calls=calls, cost=cost) from None
        cost += res.cost_usd
        wav = ctx.workdir / f"{asset_key}.wav"
        wav.write_bytes(res.wav)
        sha = sha256_file(wav)
        key = ctx.key(sb_revision(ctx), wav.name)
        ctx.store.put_immutable(key, wav, "audio/wav")
        provenance = {"origin": "tts", "created_by": ctx.worker_id, "tool": res.model,
                      "prompt_or_brief_ref": f"{voice['voice']} · beat {b.beat_id}", "source_refs": list(b.claim_ids)}
        with ctx.conn.transaction():
            asset_id = ctx.conn.execute(
                """INSERT INTO assets (asset_key, episode_id, kind, object_key, sha256, content_type, byte_size,
                                       provenance, created_by)
                   VALUES (%s, %s, 'narration', %s, %s, 'audio/wav', %s, %s::jsonb, %s) RETURNING id""",
                (asset_key, ctx.claim.episode_id, key, sha, wav.stat().st_size, json.dumps(provenance),
                 ctx.worker_id)).fetchone()[0]
            ctx.conn.execute("""INSERT INTO asset_clearances (asset_id, intended_use, status, decided_by)
                                VALUES (%s, 'production', 'pending', %s)""", (asset_id, ctx.worker_id))
            ctx.conn.execute(
                """INSERT INTO tts_requests (purpose, episode_id, voice_name, model, style, text, input_tokens,
                                             output_tokens, seconds, est_cost_usd, outcome, asset_id)
                   VALUES ('narration', %s, %s, %s, %s, %s, %s, %s, %s, %s, 'generated', %s)""",
                (ctx.claim.episode_id, voice["voice"], voice["model"], voice["style"], text, res.input_tokens,
                 res.output_tokens, res.seconds, res.cost_usd, asset_id))
        out.append(BeatAudio(b.beat_id, wav, res.seconds, text, asset_key, sha))
    out = [_faster(ctx, a) for a in out]
    ctx.log("narration ready", beats=len(out), cost=round(cost, 6), new_requests=calls)
    return out, cost, calls


def _faster(ctx, a: BeatAudio) -> BeatAudio:
    """The stored narration is as spoken; the Short plays it at VOICE_SPEED (owner, 2026-12-02), pitch kept."""
    from app.adapters.vertex import wav_seconds
    from app.control.voice import VOICE_SPEED, speed_up

    if abs(VOICE_SPEED - 1.0) < 1e-6:
        return a
    fast = ctx.workdir / f"{a.asset_key}-x{VOICE_SPEED:g}.wav"
    data = speed_up(Path(a.wav).read_bytes(), VOICE_SPEED)
    fast.write_bytes(data)
    return BeatAudio(a.beat_id, fast, wav_seconds(data), a.text, a.asset_key, a.sha256)


def sb_revision(ctx) -> int:
    return ctx.conn.execute("SELECT revision FROM document_revisions WHERE id = %s",
                            (ctx.claim.input_revision_id,)).fetchone()[0]


def locate_cues(ctx, gemini, model: str, sb: Storyboard, panels: dict[str, Path], audio: list[BeatAudio],
                tl: Timeline) -> tuple[list[Cue], float, int]:
    from app.adapters.http import ProviderError

    by_beat = {a.beat_id: a for a in audio}
    cues, cost, calls = [], 0.0, 0
    for b in sb.beats:
        start, end = tl.beats[b.beat_id]
        cues += [Cue(c.beat_id, c.kind, c.box, start + c.start - b.short.start,
                     min(start + c.end - b.short.start, end), c.label, c.source) for c in storyboard_cues(b)]
        if not wants_cue(b) or any(c.beat_id == b.beat_id for c in cues):
            continue
        a = by_beat.get(b.beat_id)
        line_seconds = a.seconds if a else end - start
        prompt = CUE_PROMPT.format(panel=b.panel_id, note=b.graphic_instructions, line=b.voiceover)
        calls += 1
        try:
            path = panels[b.panel_id]
            mime = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}.get(path.suffix, "image/png")
            res = gemini.json_from_image(model, path.read_bytes(), mime, prompt)
        except ProviderError as exc:
            cost += exc.cost
            ctx.log("cue not placed", beat=b.beat_id, error=str(exc)[:200])
            if exc.kind in ("auth", "quota"):
                raise
            continue
        cost += res.cost_usd
        found = parse_cues(res.data, b, start, line_seconds, end)
        ctx.log("cues placed", beat=b.beat_id, cues=[(c.kind, c.label) for c in found])
        cues += found
    return cues, cost, calls
