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


def render_fixture_preview(settings: Settings, kristen_dir: Path, out_dir: Path, name: str = "fixture_preview",
                           narration: Path | None = None) -> tuple[Path, Path, RenderChecks]:
    """Render the five-panel test animatic: Kristen poses and panel labels, with the seeded test
    narration (padded with silence to the panel length) or, without one, a quiet tone."""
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
    n = len(FIXTURE_PANELS)
    if narration is not None:
        args += ["-i", str(narration)]
        filters.append(f"[{n}:a]aresample=48000,apad=whole_dur={total}[aout]")
    else:
        args += ["-f", "lavfi", "-t", f"{total}", "-i", "sine=frequency=330:sample_rate=48000"]
        filters.append(f"[{n}:a]volume=0.05[aout]")
    args += ["-filter_complex", ";".join(filters),
             "-map", "[vout]", "-map", "[aout]",
             "-c:v", PRESET["vcodec"], "-preset", PRESET["preset"], "-crf", str(PRESET["crf"]),
             "-pix_fmt", PRESET["pix_fmt"], "-c:a", PRESET["acodec"], "-b:a", PRESET["audio_bitrate"],
             "-movflags", "+faststart", "-t", f"{total}", str(media)]

    result = subprocess.run(args, capture_output=True, text=True)
    if result.returncode != 0:
        raise RenderError(f"ffmpeg failed: {result.stderr.strip()[:500]}")
    write_fixture_captions(captions)
    return media, captions, probe(settings, media, captions)


# ---------------------------------------------------------------------------
# Stage handlers: animatic (rough preview) and render (final cut)
# ---------------------------------------------------------------------------

def _cleared_asset(ctx, asset_key: str) -> tuple[int, str, str]:
    """An asset seeded by the operator with production clearance: (id, sha256, object_key).

    Workers never clear assets themselves; a missing or uncleared asset blocks on the operator.
    """
    from app.workers.base import Blocked

    row = ctx.conn.execute(
        """SELECT a.id, a.sha256, a.object_key FROM assets a
           WHERE a.asset_key = %s AND EXISTS (
               SELECT 1 FROM current_asset_clearances c WHERE c.asset_id = a.id
                 AND c.intended_use = 'production' AND c.status = 'cleared')""", (asset_key,)).fetchone()
    if row is None:
        raise Blocked("operator", f"{asset_key} is not seeded or not cleared for production (run `comic-spy seed`)")
    return row


def _fetch_inputs(ctx) -> tuple[Path, Path, list[tuple[str, str]]]:
    """Fetch Kristen poses and the test narration, verifying each checksum. Returns
    (kristen_dir, narration_path, [(asset_key, sha256)] for the manifest)."""
    from app.control.seed import NARRATION_ASSET, kristen_asset_key
    from app.workers.base import verify_object
    from app.workers.fixtures import KRISTEN_POSES

    kristen_dir = ctx.workdir / "kristen"
    kristen_dir.mkdir(exist_ok=True)
    used = []
    for pose in KRISTEN_POSES:
        key = kristen_asset_key(pose)
        _, sha, object_key = _cleared_asset(ctx, key)
        fetched = verify_object(ctx, object_key, sha)
        fetched.rename(kristen_dir / f"{pose}.png")
        used.append((key, sha))
    _, nsha, nkey = _cleared_asset(ctx, NARRATION_ASSET)
    narration = verify_object(ctx, nkey, nsha)
    used.append((NARRATION_ASSET, nsha))
    ctx.log("fetched cleared inputs", assets=len(used))
    return kristen_dir, narration, used


class _RenderStage:
    kind = "animatic"
    next_stage = "editorial_animatic"

    def produce(self, ctx):
        from app.config import Providers
        from app.workers.base import Blocked

        status = ctx.conn.execute("SELECT handoff_status FROM document_revisions WHERE id = %s",
                                  (ctx.claim.input_revision_id,)).fetchone()[0]
        if status != "ready_for_production":
            raise Blocked("script", f"storyboard revision {ctx.claim.input_revision_id} is {status}")
        if ctx.live:
            raise Blocked("operator", "live illustration and narration are not wired yet (Milestone 3)")
        kristen_dir, narration, used = _fetch_inputs(ctx)
        media, captions, checks = render_fixture_preview(
            ctx.settings, kristen_dir, ctx.workdir, name=self.kind, narration=narration)
        ctx.log("rendered", kind=self.kind, seconds=checks.duration_seconds, checks_passed=checks.passed,
                errors=checks.errors)
        if not checks.passed:
            raise Blocked("production", f"{self.kind} failed technical checks: {checks.errors}")
        return media, captions, checks, used

    def register(self, ctx, produced):
        from app.control.seed import FIXTURE_CLEARANCE, KRISTEN_CLEARANCE
        from app.workers.base import Done, register_asset, register_revision, upload

        media, captions, checks, used = produced[:4]
        extras = produced[4] if len(produced) > 4 else None
        sb_rev = ctx.conn.execute("SELECT revision FROM document_revisions WHERE id = %s",
                                  (ctx.claim.input_revision_id,)).fetchone()[0]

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
            if extras is not None:   # live: each input with its kind, beats and current clearance reference
                entries = []
                for u in used:
                    ref = ctx.conn.execute(
                        """SELECT c.reference FROM assets a JOIN current_asset_clearances c ON c.asset_id = a.id
                           WHERE a.asset_key = %s AND a.sha256 = %s AND c.intended_use = 'production'
                             AND c.status = 'cleared'""", (u["asset_key"], u["sha256"])).fetchone()
                    entries.append({"asset_key": u["asset_key"], "sha256": u["sha256"], "kind": u["kind"],
                                    "beats": u["beats"], "clearance_ref": ref[0] if ref else None})
            else:
                entries = [
                    {"asset_key": k, "sha256": sha_, "beats": ["B01", "B02", "B03", "B04", "B05"],
                     "kind": "temp_narration" if k.startswith("FIXTURE") else "kristen_reference",
                     "clearance_ref": FIXTURE_CLEARANCE if k.startswith("FIXTURE") else KRISTEN_CLEARANCE}
                    for k, sha_ in used]
            manifest = {"schema_version": "asset_manifest/1", "episode_code": ctx.claim.episode_code,
                        "storyboard_revision_id": ctx.claim.input_revision_id, "entries": entries}
            manifest_id, _ = register_revision(ctx, "asset_manifest", "asset_manifest/1", manifest, "approved",
                                               input_revision_id=ctx.claim.input_revision_id)

        render_id = ctx.conn.execute(
            """INSERT INTO renders (episode_id, kind, storyboard_revision_id, manifest_revision_id, renderer_image,
                                    ffmpeg_build, settings, media_asset_id, captions_asset_id, sha256, checks,
                                    job_attempt_id)
               VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s::jsonb, %s) RETURNING id""",
            (ctx.claim.episode_id, self.kind, ctx.claim.input_revision_id, manifest_id,
             f"local:{ctx.settings.worker_version}", ffmpeg_build(ctx.settings),
             json.dumps({**PRESET, **(extras or {}).get("settings", {})}),
             media_id, captions_id, sha, checks.model_dump_json(), ctx.attempt_id)).fetchone()[0]
        ctx.conn.execute("UPDATE episodes SET current_render_id = %s WHERE id = %s", (render_id, ctx.claim.episode_id))
        ctx.log("registered render", render_id=render_id, kind=self.kind, sha256=sha[:12])
        return Done(render_id=render_id, next_stages=(self.next_stage,), output_keys=(key,),
                    provider_calls=(extras or {}).get("calls", 0), cost=(extras or {}).get("cost", 0.0))


def produce_live(ctx, kind: str, gemini=None):
    """Approved panels + Kristen's narration + cues, labels and captions (app/workers/live_render.py).

    animatic: Gemini places the arrows and circles; they're saved with the render so the editor approves
              exactly what they saw.
    final:    needs the editor's approval of this storyboard revision's animatic (`cs render approve`), reuses
              its narration and cue positions (no new model calls), and adds the captions file and manifest.
    """
    from dataclasses import asdict

    from app.adapters.http import ProviderError
    from app.adapters.vertex import GeminiVertex, ServiceAccountToken, SpeechPrices
    from app.control.voice import current_voice
    from app.workers import live_render as lr
    from app.workers.base import Blocked, verify_object

    s = ctx.settings
    status, content = ctx.conn.execute("SELECT handoff_status, content FROM document_revisions WHERE id = %s",
                                       (ctx.claim.input_revision_id,)).fetchone()
    if status != "ready_for_production":
        raise Blocked("script", f"storyboard revision {ctx.claim.input_revision_id} is {status}")
    sb = lr.Storyboard.model_validate(content)
    approved = lr.approved_panels(ctx.conn, ctx.claim.input_revision_id, sb)
    missing = [p.panel_id for p in sb.panels if p.panel_id not in approved]
    if missing:
        raise Blocked("operator", f"no approved image for {', '.join(missing)} "
                                  f"(scripts/panel_images.sh {ctx.claim.episode_code}, then cs images approve)")
    voice = current_voice(ctx.conn)
    if voice is None:
        raise Blocked("operator", "Kristen's voice isn't chosen yet (scripts/voice_samples.sh, then cs voice approve)")
    approved_animatic = None
    if kind == "final":
        approved_animatic = ctx.conn.execute(
            """SELECT r.id, r.settings FROM animatic_approvals ap JOIN renders r ON r.id = ap.render_id
               WHERE r.storyboard_revision_id = %s ORDER BY ap.id DESC LIMIT 1""",
            (ctx.claim.input_revision_id,)).fetchone()
        if approved_animatic is None:
            raise Blocked("editor", f"watch the animatic and approve it first: cs render approve "
                                    f"{ctx.claim.episode_code}")
    if gemini is None and not s.vertex_key_file:
        raise Blocked("operator", "VERTEX_KEY_FILE is not set in the render service")
    panels = {}
    for pid, (asset_key, sha, object_key) in approved.items():
        path = verify_object(ctx, object_key, sha)
        panels[pid] = path.rename(ctx.workdir / f"panel_{pid}{path.suffix}")
    gemini = gemini or GeminiVertex(
        ServiceAccountToken(s.vertex_key_file, timeout=60), project=s.google_cloud_project or "",
        location=s.google_cloud_location, timeout=s.provider_timeout_seconds,
        usd_per_mtok_in=s.gemini_usd_per_mtok_in, usd_per_mtok_out=s.gemini_usd_per_mtok_out)
    try:
        audio, cost, calls = lr.narrate(ctx, gemini, sb, voice,
                                        prices=SpeechPrices(s.tts_usd_per_mtok_in, s.tts_usd_per_mtok_out),
                                        spend_limit=s.voice_spend_limit_usd)
        timeline = lr.plan_timeline(sb, {a.beat_id: a.seconds for a in audio})
        if kind == "final":
            cues = [lr.Cue(**{**c, "box": tuple(c["box"])}) for c in (approved_animatic[1] or {}).get("cues", [])]
        else:
            cues, cue_cost, cue_calls = lr.locate_cues(ctx, gemini, s.reference_model, sb, panels, audio, timeline)
            cost, calls = cost + cue_cost, calls + cue_calls
    except ProviderError as exc:  # auth or quota: the operator has to act
        raise Blocked("operator", f"Vertex AI: {exc}") from None
    except lr.LiveRenderError as exc:
        raise Blocked("script", str(exc)) from None
    try:
        media, captions, checks, timeline = lr.render_animatic(s, sb, panels, audio, cues, ctx.workdir,
                                                               name="final" if kind == "final" else "animatic")
    except lr.LiveRenderError as exc:
        raise Blocked("production", str(exc), provider_calls=calls, cost=cost) from None
    ctx.log("rendered", kind=kind, seconds=checks.duration_seconds, target=sb.target_duration, cues=len(cues),
            checks_passed=checks.passed, errors=checks.errors, cost=round(cost, 6))
    if not checks.passed:
        raise Blocked("production", f"{kind} failed technical checks: {checks.errors}", provider_calls=calls,
                      cost=cost)
    beats_of = {p.panel_id: [b.beat_id for b in sb.beats if b.panel_id == p.panel_id] for p in sb.panels}
    used = [{"asset_key": k, "sha256": sha, "kind": "illustration", "beats": beats_of[pid]}
            for pid, (k, sha, _) in approved.items()]
    used += [{"asset_key": a.asset_key, "sha256": a.sha256, "kind": "narration", "beats": [a.beat_id]} for a in audio]
    settings = {"cues": [{**asdict(c), "box": list(c.box)} for c in cues], "voice": voice["voice"],
                "tts_model": voice["model"], "inputs": used, "timeline": timeline.beats,
                "approved_animatic_render_id": approved_animatic[0] if approved_animatic else None}
    return media, captions, checks, used, \
        {"calls": calls, "cost": cost, "settings": settings}


class AnimaticHandler(_RenderStage):
    kind = "animatic"
    next_stage = "editorial_animatic"

    def __init__(self, gemini=None):
        self.gemini = gemini  # tests inject a fake; otherwise built from the render service's Vertex key

    def produce(self, ctx):
        if ctx.live:  # a real storyboard never gets a fixture animatic
            return produce_live(ctx, "animatic", self.gemini)
        return super().produce(ctx)


class FinalRenderHandler(_RenderStage):
    kind = "final"
    next_stage = "editorial_final"

    def __init__(self, gemini=None):
        self.gemini = gemini

    def produce(self, ctx):
        if ctx.live:
            return produce_live(ctx, "final", self.gemini)
        return super().produce(ctx)
