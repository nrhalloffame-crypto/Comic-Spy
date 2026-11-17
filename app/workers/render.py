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


def render_fixture_preview(settings: Settings, kristen_dir: Path, out_dir: Path,
                           name: str = "fixture_preview") -> tuple[Path, Path, RenderChecks]:
    """Render the five-panel test animatic: Kristen poses, panel labels, a tone as temp narration."""
    out_dir.mkdir(parents=True, exist_ok=True)
    media, captions = out_dir / f"{name}.mp4", out_dir / f"{name}.vtt"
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


# ---------------------------------------------------------------------------
# Stage handlers: animatic (rough preview) and render (final cut)
# ---------------------------------------------------------------------------

def _kristen_assets(ctx) -> list[tuple[str, int, str, Path]]:
    """Register Kristen's approved poses as shared, cleared assets. Returns (asset_key, id, sha, path)."""
    from app.adapters.storage import ObjectExists, sha256_file, shared_key
    from app.workers.base import register_asset
    from app.workers.fixtures import KRISTEN_POSES

    from app.config import REPO_ROOT

    out = []
    for pose in KRISTEN_POSES:
        path = REPO_ROOT / "tests" / "fixtures" / "kristen" / f"{pose}.png"
        key = shared_key(ctx.settings.app_env.value, "kristen", path.name)
        try:
            ctx.store.put_immutable(key, path, "image/png")
        except ObjectExists:
            pass
        sha = sha256_file(path)
        asset_key = f"KRISTEN-{pose.upper().replace('_', '-')}"
        asset_id = register_asset(ctx, asset_key, key, sha, path.stat().st_size, "kristen_reference", "image/png",
                                  {"origin": "kristen_reference", "created_by": "content_formatting_guide"},
                                  shared=True)
        out.append((asset_key, asset_id, sha, path))
    return out


def _ensure_cleared(ctx, asset_id: int, reference: str) -> None:
    exists = ctx.conn.execute(
        """SELECT 1 FROM asset_clearances WHERE asset_id = %s AND intended_use = 'production'
           AND status = 'cleared'""", (asset_id,)).fetchone()
    if not exists:
        ctx.conn.execute(
            """INSERT INTO asset_clearances (asset_id, intended_use, status, reference, decided_by)
               VALUES (%s, 'production', 'cleared', %s, %s)""", (asset_id, reference, ctx.worker_id))


class _RenderStage:
    kind = "animatic"
    next_stage = "editorial_animatic"

    def produce(self, ctx):
        from app.config import Providers, REPO_ROOT
        from app.workers.base import Blocked

        status = ctx.conn.execute("SELECT handoff_status FROM document_revisions WHERE id = %s",
                                  (ctx.claim.input_revision_id,)).fetchone()[0]
        if status != "ready_for_production":
            raise Blocked("script", f"storyboard revision {ctx.claim.input_revision_id} is {status}")
        if ctx.settings.providers is not Providers.fixture:
            raise Blocked("operator", "live illustration and narration are not wired yet (Milestone 3)")
        media, captions, checks = render_fixture_preview(
            ctx.settings, REPO_ROOT / "tests" / "fixtures" / "kristen", ctx.workdir, name=self.kind)
        ctx.log("rendered", kind=self.kind, seconds=checks.duration_seconds, checks_passed=checks.passed,
                errors=checks.errors)
        if not checks.passed:
            raise Blocked("production", f"{self.kind} failed technical checks: {checks.errors}")
        return media, captions, checks

    def register(self, ctx, produced):
        from app.workers.base import Done, register_asset, register_revision, upload
        from app.workers.fixtures import FIXTURE_CLEARANCE

        media, captions, checks = produced
        sb_rev = ctx.conn.execute("SELECT revision FROM document_revisions WHERE id = %s",
                                  (ctx.claim.input_revision_id,)).fetchone()[0]
        kristen = _kristen_assets(ctx)
        for _, asset_id, _, _ in kristen:
            _ensure_cleared(ctx, asset_id, "content-guide:approved-kristen-reference")

        key, sha, size = upload(ctx, media, sb_rev, "video/mp4")
        prefix = f"{ctx.claim.episode_code}-{self.kind.upper()}-R{sb_rev}-A{ctx.claim.attempt_no}"
        media_id = register_asset(ctx, f"{prefix}-MP4", key, sha, size, "render" if self.kind == "final" else "preview",
                                  "video/mp4", {"origin": "render", "created_by": ctx.worker_id,
                                                "tool": ffmpeg_build(ctx.settings)})
        captions_id = manifest_id = None
        if self.kind == "final":
            ckey, csha, csize = upload(ctx, captions, sb_rev, "text/vtt")
            captions_id = register_asset(ctx, f"{prefix}-VTT", ckey, csha, csize, "captions", "text/vtt",
                                         {"origin": "render", "created_by": ctx.worker_id})
            manifest = {
                "schema_version": "asset_manifest/1", "episode_code": ctx.claim.episode_code,
                "storyboard_revision_id": ctx.claim.input_revision_id,
                "entries": [{"asset_key": k, "sha256": s, "kind": "kristen_reference",
                             "clearance_ref": "content-guide:approved-kristen-reference", "beats": []}
                            for k, _, s, _ in kristen],
                # The fixture's temporary narration is a generated test tone mixed by FFmpeg, not a stored asset.
                "fixture_note": f"FIXTURE render; temp narration is a synthetic tone ({FIXTURE_CLEARANCE})",
            }
            manifest_id, _ = register_revision(ctx, "asset_manifest", "asset_manifest/1", manifest, "approved",
                                               input_revision_id=ctx.claim.input_revision_id)

        render_id = ctx.conn.execute(
            """INSERT INTO renders (episode_id, kind, storyboard_revision_id, manifest_revision_id, renderer_image,
                                    ffmpeg_build, settings, media_asset_id, captions_asset_id, sha256, checks,
                                    job_attempt_id)
               VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s::jsonb, %s) RETURNING id""",
            (ctx.claim.episode_id, self.kind, ctx.claim.input_revision_id, manifest_id,
             f"local:{ctx.settings.worker_version}", ffmpeg_build(ctx.settings), json.dumps(PRESET),
             media_id, captions_id, sha, checks.model_dump_json(), ctx.attempt_id)).fetchone()[0]
        ctx.conn.execute("UPDATE episodes SET current_render_id = %s WHERE id = %s", (render_id, ctx.claim.episode_id))
        ctx.log("registered render", render_id=render_id, kind=self.kind, sha256=sha[:12])
        return Done(render_id=render_id, next_stages=(self.next_stage,), output_keys=(key,))


class AnimaticHandler(_RenderStage):
    kind = "animatic"
    next_stage = "editorial_animatic"


class FinalRenderHandler(_RenderStage):
    kind = "final"
    next_stage = "editorial_final"
