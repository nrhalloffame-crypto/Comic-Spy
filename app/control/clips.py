"""Animated panels: Veo image-to-video (owner's test of option B, 2026-11-21).

Veo animates each approved panel image into a short clip; the approved art is the clip's first frame, and the
prompt asks it to keep the style, characters and composition and only add gentle motion. Video only: Kristen's
narration replaces Veo's audio. One clip per panel image, model and prompt, made once and reused. Requests are
recorded with their cost and stop at VIDEO_SPEND_LIMIT_USD.

`veo_preview` renders a preview file only (like the parallax preview): animated clips for the chosen panels,
parallax for the others when they have depth maps, the same narration, captions and cue positions.
"""
from __future__ import annotations

import datetime as dt
import json
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from app.adapters.http import ProviderError
from app.adapters.storage import ObjectStore, sha256_file, shared_key
from app.contracts.handoffs import Panel, Storyboard
from app.control.images import ImageError, _kristen_reference, approved_images

STYLE = ("Animate this exact illustration for a vertical comic-explainer video. Keep its art style, colours, "
         "characters and composition exactly as they are. Add no new characters, objects or text, no camera cuts "
         "and no scene change; the camera holds steady with a very slow push-in. Motion is gentle and natural.")

MOTION = {
    "question": "The white cat narrator in round glasses and a trench coat stays where she is: she blinks, tilts "
                "her head a little and her tail sways.",
    "screen_setup": "The action in the picture plays out slowly, as described: {direction}",
    "comic_evidence": "The moment in the picture comes alive slowly, as described: {direction}",
    "comparison_reveal": "Both halves of the stacked picture stay in place and the dividing band stays still; "
                         "inside each half there is small, subtle movement.",
    "character_payoff": "The white cat narrator in round glasses and a trench coat stays where she is: she blinks "
                        "slowly, her ears twitch and her tail sways; she settles into a calm, satisfied look.",
}


@dataclass
class ClipOutcome:
    panel_id: str
    cost: float = 0.0
    asset_key: str | None = None
    reused: bool = False
    error: str | None = None


def motion_prompt(panel: Panel) -> str:
    return STYLE + " " + MOTION[panel.purpose].format(direction=panel.illustration_direction)


def total_spend(conn) -> float:
    return float(conn.execute("SELECT coalesce(sum(est_cost_usd), 0) FROM panel_clips").fetchone()[0])


def clip_for(conn, panel_asset_key: str, model: str, prompt: str, seconds: int,
             references: list[str] | None = None) -> tuple[str, str, str] | None:
    return conn.execute(
        """SELECT c.asset_key, c.sha256, c.object_key FROM panel_clips p
           JOIN assets a ON a.id = p.panel_asset_id JOIN assets c ON c.id = p.clip_asset_id
           WHERE a.asset_key = %s AND p.model = %s AND p.prompt = %s AND p.seconds = %s AND p.outcome = 'generated'
             AND p.reference_assets = %s::text[]
           ORDER BY p.id DESC LIMIT 1""", (panel_asset_key, model, prompt, seconds, references or [])).fetchone()


def make_clips(conn, store: ObjectStore, animate, *, env: str, episode_code: str, panels: list[str], model: str,
               seconds: int, usd_per_second: float, spend_limit: float, actor: str,
               prompts: dict[str, str] | None = None,
               references: dict[str, list[str]] | None = None) -> list[ClipOutcome]:
    """`animate(image, mime, prompt, seconds) -> ClipResult`. conn in autocommit: records commit as they happen.
    `prompts` replaces the default motion prompt for those panels (practice runs direct their own motion).
    `references` names Kristen's reference poses for a panel: that panel's clip is made by reference-to-video
    (the art as the scene, Kristen from her approved poses), called as animate(..., references=[(bytes, mime)])."""

    row = conn.execute("""SELECT r.id, r.content FROM episodes e JOIN document_revisions r
                          ON r.id = e.current_storyboard_revision_id WHERE e.episode_code = %s""",
                       (episode_code,)).fetchone()
    if row is None:
        raise ImageError(f"{episode_code} has no storyboard yet")
    sb = Storyboard.model_validate(row[1])
    approved = approved_images(conn, row[0], sb)
    out: list[ClipOutcome] = []
    with tempfile.TemporaryDirectory(prefix="clips-") as tmpdir:
        tmp = Path(tmpdir)
        for p in sb.panels:
            if p.panel_id not in panels:
                continue
            a = approved.get(p.panel_id)
            if a is None:
                out.append(ClipOutcome(p.panel_id, error="no approved image"))
                continue
            prompt = (prompts or {}).get(p.panel_id) or motion_prompt(p)
            poses = list((references or {}).get(p.panel_id) or [])
            ref_keys = [f"KRISTEN-{x.upper().replace('_', '-')}" for x in poses]
            have = clip_for(conn, a["asset_key"], model, prompt, seconds, ref_keys)
            if have:
                out.append(ClipOutcome(p.panel_id, asset_key=have[0], reused=True))
                continue
            spent = total_spend(conn)
            if spent + seconds * usd_per_second > spend_limit:
                out.append(ClipOutcome(p.panel_id, error=f"spend guard: ${spent:.2f} of VIDEO_SPEND_LIMIT_USD="
                                                        f"${spend_limit:.2f} used"))
                continue
            panel_db_id, mime = conn.execute("SELECT id, content_type FROM assets WHERE asset_key = %s",
                                             (a["asset_key"],)).fetchone()
            src = store.fetch(a["object_key"], tmp / f"{p.panel_id}.src")
            try:
                if poses:
                    refs = [_kristen_reference(conn, store, x, tmp) for x in poses]
                    res = animate(src.read_bytes(), mime, prompt, seconds, references=refs)
                else:
                    res = animate(src.read_bytes(), mime, prompt, seconds)
            except ProviderError as exc:
                conn.execute("""INSERT INTO panel_clips (panel_asset_id, model, prompt, seconds, est_cost_usd, outcome,
                                    error, reference_assets) VALUES (%s, %s, %s, %s, %s, 'failed', %s, %s)""",
                             (panel_db_id, model, prompt, seconds, exc.cost, str(exc)[:1000], ref_keys))
                if exc.status == 404:
                    raise ImageError(f"video model {model!r} isn't available to this project; set VIDEO_MODEL in "
                                     ".env") from None
                if exc.kind in ("auth", "quota"):
                    raise
                out.append(ClipOutcome(p.panel_id, exc.cost, error=str(exc)))
                continue
            digest = sha256_file_bytes(res.video)[:10]
            kind = "host-clip" if poses else "clip"      # Kristen's shots are named apart from plain animation
            path = tmp / f"{a['asset_key']}-{kind}-{digest}.mp4"
            path.write_bytes(res.video)
            key = shared_key(env, "panel-clips", path.name)
            store.put_immutable(key, path, "video/mp4")
            provenance = {"origin": "generated_graphic", "created_by": "panel_clips", "tool": res.model,
                          "prompt_or_brief_ref": f"{'reference-to-video from' if poses else 'animated'} "
                                                 f"{a['asset_key']}", "source_refs": [a["asset_key"], *ref_keys]}
            with conn.transaction():
                clip_id = conn.execute(
                    """INSERT INTO assets (asset_key, kind, object_key, sha256, content_type, byte_size, provenance,
                                           created_by)
                       VALUES (%s, 'graphic', %s, %s, 'video/mp4', %s, %s::jsonb, %s) RETURNING id""",
                    (f"{a['asset_key']}-{kind.upper()}-{digest}", key, sha256_file(path), path.stat().st_size,
                     json.dumps(provenance), actor)).fetchone()[0]
                conn.execute("""INSERT INTO panel_clips (panel_asset_id, model, prompt, seconds, est_cost_usd, outcome,
                                    clip_asset_id, reference_assets) VALUES (%s, %s, %s, %s, %s, 'generated', %s, %s)""",
                             (panel_db_id, res.model, prompt, seconds, res.cost_usd, clip_id, ref_keys))
            out.append(ClipOutcome(p.panel_id, res.cost_usd, f"{a['asset_key']}-{kind.upper()}-{digest}"))
    return out


def sha256_file_bytes(data: bytes) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()


def veo_preview(conn, store: ObjectStore, settings, animate, *, episode_code: str, panels: list[str], seconds: int,
                out_dir: Path, actor: str) -> tuple[Path, list[ClipOutcome], float]:
    from app.control.depth import depth_for
    from app.control.voice import current_voice
    from app.workers import live_render as lr

    clips = make_clips(conn, store, animate, env=settings.app_env.value, episode_code=episode_code, panels=panels,
                       model=settings.video_model, seconds=seconds, usd_per_second=settings.video_usd_per_second,
                       spend_limit=settings.video_spend_limit_usd, actor=actor)
    rev_id, content, episode_id = conn.execute(
        """SELECT r.id, r.content, e.id FROM episodes e JOIN document_revisions r
           ON r.id = e.current_storyboard_revision_id WHERE e.episode_code = %s""", (episode_code,)).fetchone()
    sb = Storyboard.model_validate(content)
    voice = current_voice(conn)
    if voice is None:
        raise ImageError("Kristen's voice isn't chosen yet")
    lines = {r[0]: r[1:] for r in conn.execute(
        """SELECT DISTINCT ON (t.text) t.text, a.object_key, a.sha256, t.seconds, a.asset_key
           FROM tts_requests t JOIN assets a ON a.id = t.asset_id
           WHERE t.purpose = 'narration' AND t.outcome = 'generated' AND t.episode_id = %s
             AND t.voice_name = %s AND t.model = %s AND t.style = %s ORDER BY t.text, t.id DESC""",
        (episode_id, voice["voice"], voice["model"], voice["style"])).fetchall()}
    anim = conn.execute("""SELECT settings FROM renders WHERE kind = 'animatic' AND storyboard_revision_id = %s
                           ORDER BY id DESC LIMIT 1""", (rev_id,)).fetchone()
    cues = [lr.Cue(**{**c, "box": tuple(c["box"])}) for c in ((anim[0] or {}).get("cues", []) if anim else [])]
    approved = approved_images(conn, rev_id, sb)
    made = {c.panel_id: c.asset_key for c in clips if c.asset_key}
    settings.render_tmp_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=settings.render_tmp_dir, prefix="veo-") as tmpdir:
        tmp = Path(tmpdir)
        panel_files, depth_files, clip_files, audio = {}, {}, {}, []
        for p in sb.panels:
            a = approved[p.panel_id]
            panel_files[p.panel_id] = store.fetch(a["object_key"], tmp / f"panel_{p.panel_id}.png")
            if p.panel_id in made:
                key = conn.execute("SELECT object_key FROM assets WHERE asset_key = %s",
                                   (made[p.panel_id],)).fetchone()[0]
                clip_files[p.panel_id] = store.fetch(key, tmp / f"clip_{p.panel_id}.mp4")
            else:
                d = depth_for(conn, a["asset_key"])
                if d:
                    depth_files[p.panel_id] = store.fetch(d[2], tmp / f"depth_{p.panel_id}.png")
        for b in sb.beats:
            text = b.voiceover.strip()
            if text not in lines:
                raise ImageError(f"no narration yet for {b.beat_id}; render the animatic first")
            key, sha, secs, akey = lines[text]
            audio.append(lr.BeatAudio(b.beat_id, store.fetch(key, tmp / f"{b.beat_id}.wav"), float(secs), text,
                                      akey, sha))
        media, _, checks, tl = lr.render_animatic(settings, sb, panel_files, audio, cues, tmp, name="veo",
                                                  depths=depth_files, clips=clip_files)
        if not checks.passed:
            raise ImageError(f"preview failed its technical checks: {checks.errors}")
        out_dir.mkdir(parents=True, exist_ok=True)
        dest = out_dir / f"veo-preview-{dt.datetime.now(dt.timezone.utc).strftime('%Y%m%d-%H%M%S')}.mp4"
        shutil.copyfile(media, dest)
    return dest, clips, tl.total
