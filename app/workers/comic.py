"""Motion-comic rendering (owner's request 2026-11-22): movement in every scene that follows the narration.

Agent 2 plans each panel as a few shot beats, each tied to a phrase Kristen says:
  camera  push_to (zoom in on a target), pan_to (slide to a target, keeping the zoom), pull_out (back to the
          whole panel), hold, or jolt (a short impact shake: two swings, gone in 0.3 s)
  effect  speed_lines (focus lines rushing in) or impact_burst (a jagged burst behind a sound word)
  sound word  our own lettering, e.g. WHAM! (never text copied from a comic)
and a transition into the panel: cut, slide_left, slide_up, wipe or iris. Kristen's lines appear in yellow
comic narration boxes, and every panel gets a comic border and gutter.

The camera path is one sum of eased steps, so moves never jump: value(T) = start + sum of each step's change times
its S-curve progress. Moves work at 2x size (as R1) to keep slow moves free of shimmer.
"""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

CAMERAS = ("push_to", "pan_to", "pull_out", "hold", "jolt")
EFFECTS = ("none", "speed_lines", "impact_burst")
TRANSITIONS = {"cut": ("fade", 0.05), "slide_left": ("slideleft", 0.4), "slide_up": ("slideup", 0.4),
               "wipe": ("wipeleft", 0.4), "iris": ("circleopen", 0.45)}
ZOOM = {"gentle": 0.15, "medium": 0.28, "strong": 0.45}
MOVE_SECONDS = {"gentle": 1.2, "medium": 0.85, "strong": 0.55}
BASE_ZOOM = 1.05            # a little margin so a jolt never shows the edge
PAN_ZOOM = 1.25             # a pan needs room to travel
JOLT_SECONDS, JOLT_PIXELS = 0.3, 26
MAX_SOUND_WORD = 12
FPS, WIDTH, HEIGHT = 30, 1080, 1920
HI = "scale=2700:4800:force_original_aspect_ratio=increase,crop=2700:4800"
BOX_FILL, BOX_EDGE, BOX_TEXT = "0xFFE45C", "black", "black"


@dataclass(frozen=True)
class ShotBeat:
    at: float                                   # seconds from the panel's start
    camera: str = "hold"
    target: tuple[float, float] | None = None   # 0-1 of the panel art
    strength: str = "medium"
    effect: str = "none"
    sound_word: str = ""
    on_words: str = ""                          # the phrase it's tied to (resolved to `at` at render time)


@dataclass(frozen=True)
class ComicPanel:
    beats: tuple[ShotBeat, ...] = ()
    transition_in: str = "cut"


@dataclass
class Effect:
    kind: str           # speed_lines | impact_burst | sound_word
    start: float        # absolute seconds
    end: float
    x: float = 0.5      # screen position, 0-1
    y: float = 0.4
    text: str = ""


@dataclass
class Step:
    start: float
    seconds: float
    z: float
    cx: float
    cy: float


@dataclass
class CameraPath:
    z0: float = BASE_ZOOM
    steps: list[Step] = field(default_factory=list)
    jolts: list[float] = field(default_factory=list)

    def state_at(self, t: float) -> tuple[float, float, float]:
        z, cx, cy = self.z0, 0.5, 0.5
        for s in self.steps:
            p = min(max((t - s.start) / s.seconds, 0.0), 1.0)
            e = p * p * (3 - 2 * p)
            pz, pcx, pcy = z, cx, cy
            z, cx, cy = pz + (s.z - pz) * e, pcx + (s.cx - pcx) * e, pcy + (s.cy - pcy) * e
            if p < 1:
                break
        return z, cx, cy


def clean_sound_word(text: str) -> str:
    t = re.sub(r"[^A-Za-z!?\-']", "", (text or "").upper())[:MAX_SOUND_WORD]
    return t if len(t.strip("!?-'")) >= 2 else ""


def camera_path(panel: ComicPanel, seconds: float) -> CameraPath:
    """Absolute camera states for one panel: each move eases from the previous state to its own."""
    path = CameraPath()
    z, cx, cy = BASE_ZOOM, 0.5, 0.5
    beats = sorted(panel.beats, key=lambda b: b.at)
    for i, b in enumerate(beats):
        if b.camera == "jolt":
            path.jolts.append(b.at)
            continue
        if b.camera == "hold":
            continue
        nxt = beats[i + 1].at if i + 1 < len(beats) else seconds
        dur = max(0.3, min(MOVE_SECONDS.get(b.strength, 0.85), nxt - b.at - 0.15, seconds - b.at - 0.3))
        tx, ty = b.target or (cx, cy)
        if b.camera == "push_to":
            z, cx, cy = BASE_ZOOM + ZOOM.get(b.strength, 0.28), tx, ty
        elif b.camera == "pan_to":
            z, cx, cy = max(z, PAN_ZOOM), tx, ty
        elif b.camera == "pull_out":
            z, cx, cy = BASE_ZOOM, 0.5, 0.5
        path.steps.append(Step(round(b.at, 3), round(dur, 3), round(z, 4), round(cx, 4), round(cy, 4)))
    return path


def _eased(s: Step) -> str:
    p = f"clip((on/{FPS}-{s.start})/{s.seconds},0,1)"
    return f"({p})*({p})*(3-2*({p}))"


def camera_filter(path: CameraPath) -> str:
    """zoompan expressions for the path: z, x, y as sums of eased steps, plus decaying jolts on x and y."""
    z, cx, cy = str(path.z0), "0.5", "0.5"
    pz, pcx, pcy = path.z0, 0.5, 0.5
    for s in path.steps:
        e = _eased(s)
        z += f"+{s.z - pz:.4f}*{e}"
        cx += f"+{s.cx - pcx:.4f}*{e}"
        cy += f"+{s.cy - pcy:.4f}*{e}"
        pz, pcx, pcy = s.z, s.cx, s.cy
    shake_x = shake_y = ""
    for j in path.jolts:
        u = f"(on/{FPS}-{j:.3f})"
        env = f"if(between({u},0,{JOLT_SECONDS}),(1-{u}/{JOLT_SECONDS}),0)"
        shake_x += f"+{JOLT_PIXELS * 2.5:.1f}*sin(2*PI*6.6*{u})*{env}"
        shake_y += f"+{JOLT_PIXELS * 1.5:.1f}*sin(2*PI*5.1*{u}+1.3)*{env}"
    x = f"clip(iw*({cx})-iw/zoom/2{shake_x},0,iw-iw/zoom)"
    y = f"clip(ih*({cy})-ih/zoom/2{shake_y},0,ih-ih/zoom)"
    return (f"[0:v]{HI},zoompan=z='{z}':d=1:x='{x}':y='{y}':s={WIDTH}x{HEIGHT}:fps={FPS},"
            f"setsar=1,format=yuv420p[v]")


MAX_STRETCH = 1.15   # a clip is slowed at most this much (more reads as slow motion); then its last frame holds


def clip_camera_filter(path: CameraPath, seconds: float, clip_seconds: float) -> str:
    """The comic camera over an animated clip: the clip plays at (nearly) natural speed, its last frame holds
    for any time left, and the same word-timed camera path moves over it."""
    stretch = min(max(seconds / clip_seconds, 1.0), MAX_STRETCH) if clip_seconds > 0 else 1.0
    still = camera_filter(path)
    moves = still.split("zoompan=", 1)[1]
    return (f"[0:v]{HI},setpts=PTS*{stretch:.4f},fps={FPS},tpad=stop_mode=clone:stop_duration={seconds + 1:.2f},"
            f"zoompan={moves}")


def screen_point(path: CameraPath, t: float, target: tuple[float, float]) -> tuple[float, float]:
    """Where a point of the panel art sits on screen at time t (0-1), kept inside the safe area."""
    z, cx, cy = path.state_at(t)
    w = 1 / z
    left = min(max(cx - w / 2, 0.0), 1 - w)
    top = min(max(cy - w / 2, 0.0), 1 - w)
    sx, sy = (target[0] - left) / w, (target[1] - top) / w
    return round(min(max(sx, 0.2), 0.8), 3), round(min(max(sy, 0.2), 0.6), 3)


def effects_for(panel: ComicPanel, path: CameraPath, panel_start: float, panel_end: float) -> list[Effect]:
    out = []
    for b in panel.beats:
        arrive = b.at + (MOVE_SECONDS.get(b.strength, 0.85) * 0.6 if b.camera in ("push_to", "pan_to") else 0.0)
        t0 = panel_start + b.at
        if b.effect == "speed_lines":
            out.append(Effect("speed_lines", t0, min(t0 + 0.7, panel_end - 0.05)))
        word = clean_sound_word(b.sound_word)
        if b.effect == "impact_burst" or word:
            x, y = screen_point(path, arrive, b.target or (0.5, 0.45))
            s = panel_start + arrive
            e = min(s + 1.1, panel_end - 0.05)
            if b.effect == "impact_burst":
                out.append(Effect("impact_burst", s, e, x, y))
            if word:
                out.append(Effect("sound_word", s + 0.03, e, x, y, word))
    return out


def sound_word_png(ffmpeg: str, font: Path, text: str, out: Path) -> Path:
    """Comic lettering on a transparent card: yellow letters, thick black outline."""
    t = text.replace("\\", "").replace("'", "’").replace(":", "\\:")
    graph = (f"color=c=black@0.0:s=1000x420,format=rgba,drawtext=fontfile={font}:text='{t}':fontsize=230:"
             f"fontcolor=0xFFD21F:borderw=14:bordercolor=black:shadowx=10:shadowy=10:shadowcolor=black@0.85:"
             f"x=(w-text_w)/2:y=(h-text_h)/2")
    r = subprocess.run([ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", graph, "-frames:v", "1", str(out)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"sound word {text!r} failed: {r.stderr.strip()[-300:]}")
    return out


def pop_scale(start: float) -> str:
    """Snap in: 40% -> 115% -> 100% in a quarter second (one overshoot), then still."""
    s = f"{start:.3f}"
    return (f"if(lt(t,{s}),0.4,if(lt(t,{s}+0.15),0.4+0.75*(t-{s})/0.15,"
            f"if(lt(t,{s}+0.25),1.15-0.15*(t-{s}-0.15)/0.1,1)))")


def effect_filters(effects: list[Effect], first_input: int, overlays: Path, workdir: Path, ffmpeg: str,
                   font: Path, total: float) -> tuple[list[str], list[str], list[str]]:
    """(input args, per-input filters, overlay steps as (label, expression) pairs flattened to strings).
    Returns inputs, prepared streams [eN], and overlay expressions to chain onto the main picture."""
    args, prep, over = [], [], []
    n = first_input
    for i, fx in enumerate(effects):
        when = f"enable='between(t,{fx.start:.3f},{fx.end:.3f})'"
        fade = (f"fade=t=in:st={fx.start:.3f}:d=0.08:alpha=1,"
                f"fade=t=out:st={max(fx.end - 0.15, fx.start + 0.1):.3f}:d=0.15:alpha=1")
        if fx.kind == "speed_lines":
            png = overlays / "speed_lines.png"
            grow = f"'{WIDTH}*(1+0.12*clip((t-{fx.start:.3f})/0.7,0,1))'"
            growh = f"'{HEIGHT}*(1+0.12*clip((t-{fx.start:.3f})/0.7,0,1))'"
            prep.append(f"[{n}:v]format=rgba,scale=w={grow}:h={growh}:eval=frame,{fade}[e{i}]")
            over.append(f"[e{i}]overlay=x=(W-w)/2:y=(H-h)/2:eval=frame:{when}")
        else:
            if fx.kind == "impact_burst":
                png, size = overlays / "impact_burst.png", 520
            else:
                png, size = sound_word_png(ffmpeg, font, fx.text, workdir / f"sfx_{i}.png"), 760
            sz = pop_scale(fx.start)
            dims = (f"w='{size}*({sz})':h='{size}*({sz})'" if fx.kind == "impact_burst"
                    else f"w='{size}*({sz})':h='{int(size * 0.42)}*({sz})'")
            prep.append(f"[{n}:v]format=rgba,rotate=a=-0.12:c=none:ow=rotw(-0.12):oh=roth(-0.12),"
                        f"scale={dims}:eval=frame,{fade}[e{i}]")
            px, py = int(fx.x * WIDTH), int(fx.y * HEIGHT)
            over.append(f"[e{i}]overlay=x={px}-w/2:y={py}-h/2:eval=frame:{when}")
        args += ["-loop", "1", "-framerate", str(FPS), "-t", f"{total:.3f}", "-i", str(png)]
        n += 1
    return args, prep, over


def caption_filters(font: Path, textfile: str, y: int, when: str) -> list[str]:
    """Kristen's line as a comic narration box: black-edged yellow box, black comic lettering."""
    common = f"fontfile={font}:textfile={textfile}:fontsize=52:x=(w-text_w)/2:y={y}"
    return [f"drawtext={common}:fontcolor={BOX_EDGE}:box=1:boxcolor={BOX_EDGE}:boxborderw=24:{when}",
            f"drawtext={common}:fontcolor={BOX_TEXT}:box=1:boxcolor={BOX_FILL}:boxborderw=17:{when}"]


def border_filter() -> str:
    """A comic panel edge: white gutter, then a black ink line."""
    return ("drawbox=x=0:y=0:w=iw:h=ih:color=white:t=16,"
            "drawbox=x=16:y=16:w=iw-32:h=ih-32:color=black:t=9")


def transition(name: str) -> tuple[str, float]:
    return TRANSITIONS.get(name, TRANSITIONS["cut"])


def resolve_at(on_words: str, lines: list[tuple[str, float, float]], panel_start: float, panel_seconds: float,
               fallback: float) -> float:
    """Seconds from the panel's start when `on_words` is spoken: the whole phrase, word for word, in one of the
    panel's lines (timed by its position in the line; speech is close to even). lines: (text, start, seconds)."""
    tok = lambda text: re.findall(r"[\w'’-]+", (text or "").lower())   # noqa: E731
    phrase = tok(on_words)
    latest = max(panel_seconds - 0.4, 0.0)
    if phrase:
        for text, start, secs in lines:
            words = tok(text)
            for i in range(len(words) - len(phrase) + 1):
                if words[i:i + len(phrase)] == phrase:
                    t = start + secs * i / max(len(words), 1)
                    return round(min(max(t - panel_start, 0.0), latest), 3)
    return round(min(max(fallback, 0.0), latest), 3)
