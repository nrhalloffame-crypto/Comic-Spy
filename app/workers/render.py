"""Agent 3 render process (Implementation Guide §4.3-4.4).

Milestone 1 provides the parts every render needs: the pinned-tool fingerprint, the
ffprobe/decode/caption checks attached to each render record, and a five-panel fixture
preview used by CI and `comic-spy render fixture`. The shot-list translator for real
episodes arrives in Milestone 3.
"""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

from app.config import Settings
from app.contracts.assets import RenderChecks
from app.contracts.common import parse_timestamp

WIDTH, HEIGHT, FPS = 1080, 1920, 30
PRESET = {"vcodec": "libx264", "preset": "veryfast", "crf": 20, "pix_fmt": "yuv420p",
          "acodec": "aac", "audio_bitrate": "160k", "fps": FPS}


class RenderError(RuntimeError):
    pass


def ffmpeg_build(settings: Settings) -> str:
    """First line of `ffmpeg -version`, recorded on every render."""
    out = subprocess.run([settings.ffmpeg_bin, "-version"], capture_output=True, text=True, check=True).stdout
    return out.splitlines()[0].strip()


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------

def _vtt_cues(path: Path) -> list[tuple[float, float]]:
    cues = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if "-->" in line:
            start, end = (part.strip().split(" ")[0] for part in line.split("-->"))
            cues.append((parse_timestamp(start), parse_timestamp(end)))
    return cues


def probe(settings: Settings, media: Path, captions: Path | None = None,
          expect: tuple[int, int] = (WIDTH, HEIGHT)) -> RenderChecks:
    errors: list[str] = []
    result = subprocess.run(
        [settings.ffprobe_bin, "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(media)],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        return RenderChecks(width=0, height=0, duration_seconds=0, video_codec=None, audio_codec=None,
                            has_video=False, has_audio=False, decode_ok=False,
                            errors=[f"ffprobe failed: {result.stderr.strip()[:300]}"])
    info = json.loads(result.stdout)
    video = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), None)
    audio = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), None)
    duration = float(info.get("format", {}).get("duration") or 0)
    width, height = (video or {}).get("width", 0), (video or {}).get("height", 0)

    if video is None:
        errors.append("no video stream")
    if audio is None:
        errors.append("no audio stream")
    if (width, height) != expect:
        errors.append(f"dimensions {width}x{height}, expected {expect[0]}x{expect[1]}")
    if duration <= 0:
        errors.append("zero duration")

    decode = subprocess.run([settings.ffmpeg_bin, "-v", "error", "-i", str(media), "-f", "null", "-"],
                            capture_output=True, text=True)
    decode_ok = decode.returncode == 0 and not decode.stderr.strip()
    if not decode_ok:
        errors.append(f"decode check failed: {decode.stderr.strip()[:300]}")

    captions_ok = None
    if captions is not None:
        try:
            cues = _vtt_cues(captions)
            captions_ok = bool(cues) and all(0 <= s < e <= duration + 0.05 for s, e in cues)
            if not cues:
                errors.append("captions file has no cues")
            elif not captions_ok:
                errors.append("caption cues fall outside the finished timeline")
        except (OSError, ValueError) as exc:
            captions_ok = False
            errors.append(f"captions unreadable: {exc}")

    return RenderChecks(width=width, height=height, duration_seconds=round(duration, 3),
                        video_codec=(video or {}).get("codec_name"), audio_codec=(audio or {}).get("codec_name"),
                        has_video=video is not None, has_audio=audio is not None, decode_ok=decode_ok,
                        captions_within_timeline=captions_ok, errors=errors)


# ---------------------------------------------------------------------------
# Fixture preview
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class FixturePanel:
    panel_id: str
    title: str
    pose_file: str
    seconds: float
    caption: str


FIXTURE_PANELS = (
    FixturePanel("P1", "Kristen's question", "walking_toward_camera.png", 3.0, "FIXTURE · Kristen asks the question"),
    FixturePanel("P2", "Screen setup", "inspecting_clue.png", 5.0, "FIXTURE · Screen setup (reconstruction)"),
    FixturePanel("P3", "Comic evidence", "reading_comic.png", 6.0, "FIXTURE · Comic evidence (reconstruction)"),
    FixturePanel("P4", "Comparison reveal", "adjusting_glasses.png", 6.0, "FIXTURE · Stacked comparison reveal"),
    FixturePanel("P5", "Character payoff", "resting_crossed_paws.png", 5.0, "FIXTURE · Payoff answers the question"),
)


def _vtt_time(t: float) -> str:
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h):02d}:{int(m):02d}:{s:06.3f}"


def write_fixture_captions(path: Path, panels=FIXTURE_PANELS) -> Path:
    lines, t = ["WEBVTT", ""], 0.0
    for p in panels:
        lines += [p.panel_id, f"{_vtt_time(t + 0.1)} --> {_vtt_time(t + p.seconds - 0.1)}", p.caption, ""]
        t += p.seconds
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace(":", "\\:").replace("'", "’")


def render_fixture_preview(settings: Settings, kristen_dir: Path, out_dir: Path) -> tuple[Path, Path, RenderChecks]:
    """Render the five-panel test animatic: Kristen poses, panel labels, a tone as temp narration."""
    out_dir.mkdir(parents=True, exist_ok=True)
    media, captions = out_dir / "fixture_preview.mp4", out_dir / "fixture_preview.vtt"
    font = str(settings.render_font_file)
    if not settings.render_font_file.exists():
        raise RenderError(f"pinned font missing: {font}")

    args = [settings.ffmpeg_bin, "-y", "-v", "error"]
    filters = []
    for i, p in enumerate(FIXTURE_PANELS):
        image = kristen_dir / p.pose_file
        if not image.exists():
            raise RenderError(f"missing fixture asset: {image}")
        args += ["-loop", "1", "-t", f"{p.seconds}", "-i", str(image)]
        filters.append(
            f"[{i}:v]scale={WIDTH}:-2:force_original_aspect_ratio=decrease,"
            f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2:color=0x1b2433,fps={FPS},format=yuv420p,"
            f"drawtext=fontfile={font}:text='{p.panel_id} · {_escape(p.title)}':fontcolor=white:fontsize=64:"
            f"x=(w-text_w)/2:y=180,"
            f"drawtext=fontfile={font}:text='{_escape(p.caption)}':fontcolor=0xffd36b:fontsize=40:"
            f"x=(w-text_w)/2:y=h-320,setsar=1[v{i}]"
        )
    total = sum(p.seconds for p in FIXTURE_PANELS)
    concat_in = "".join(f"[v{i}]" for i in range(len(FIXTURE_PANELS)))
    filters.append(f"{concat_in}concat=n={len(FIXTURE_PANELS)}:v=1:a=0[vout]")
    args += ["-f", "lavfi", "-t", f"{total}", "-i", "sine=frequency=330:sample_rate=48000",
             "-filter_complex", ";".join(filters),
             "-map", "[vout]", "-map", f"{len(FIXTURE_PANELS)}:a",
             "-c:v", PRESET["vcodec"], "-preset", PRESET["preset"], "-crf", str(PRESET["crf"]),
             "-pix_fmt", PRESET["pix_fmt"], "-c:a", PRESET["acodec"], "-b:a", PRESET["audio_bitrate"],
             "-af", "volume=0.05", "-movflags", "+faststart", "-shortest", str(media)]

    result = subprocess.run(args, capture_output=True, text=True)
    if result.returncode != 0:
        raise RenderError(f"ffmpeg failed: {result.stderr.strip()[:500]}")
    write_fixture_captions(captions)
    return media, captions, probe(settings, media, captions)
