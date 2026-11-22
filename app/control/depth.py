"""Depth maps for 2.5D parallax (owner's test, 2026-11-21).

For each approved panel image of the episode's current storyboard, Gemini makes a grayscale depth map of that
exact image (white = near, black = far). The approved art is never redrawn: the renderer cuts the panel into
depth layers and moves them at different speeds. One depth map per approved image, reused forever; requests
count toward IMAGE_SPEND_LIMIT_USD.
"""
from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass
from pathlib import Path

from app.adapters.http import ProviderError
from app.adapters.storage import ObjectStore, sha256_file, shared_key
from app.adapters.vertex import ImagePrices
from app.contracts.handoffs import Storyboard
from app.control.images import EXTENSIONS, ImageError, approved_images, estimate_cost, total_spend

DEPTH_PROMPT = """Make a depth map of the attached illustration.
Output one grayscale image with exactly the same framing and composition as the input, aligned pixel for pixel:
pure white for the nearest surfaces, pure black for the farthest background, smooth gradients in between.
Every object keeps its exact outline and position. No colour, no lighting or shading, no outlines, no text,
nothing added or removed."""


@dataclass
class DepthOutcome:
    panel_id: str
    cost: float = 0.0
    asset_key: str | None = None
    reused: bool = False
    error: str | None = None


def depth_for(conn, panel_asset_key: str) -> tuple[str, str, str] | None:
    """(asset_key, sha256, object_key) of the depth map made for this panel image, if any."""
    return conn.execute(
        """SELECT d.asset_key, d.sha256, d.object_key FROM panel_depths p
           JOIN assets a ON a.id = p.panel_asset_id JOIN assets d ON d.id = p.depth_asset_id
           WHERE a.asset_key = %s AND p.outcome = 'generated'""", (panel_asset_key,)).fetchone()


def make_depths(conn, store: ObjectStore, gemini, *, env: str, episode_code: str, model: str, prices: ImagePrices,
                spend_limit: float, actor: str) -> list[DepthOutcome]:
    """conn in autocommit: each request's record commits on its own."""
    row = conn.execute("""SELECT r.id, r.content FROM episodes e JOIN document_revisions r
                          ON r.id = e.current_storyboard_revision_id WHERE e.episode_code = %s""",
                       (episode_code,)).fetchone()
    if row is None:
        raise ImageError(f"{episode_code} has no storyboard yet")
    sb = Storyboard.model_validate(row[1])
    approved = approved_images(conn, row[0], sb)
    missing = [p.panel_id for p in sb.panels if p.panel_id not in approved]
    if missing:
        raise ImageError(f"approve images for {', '.join(missing)} first")
    out: list[DepthOutcome] = []
    with tempfile.TemporaryDirectory(prefix="depth-") as tmpdir:
        tmp = Path(tmpdir)
        for p in sb.panels:
            a = approved[p.panel_id]
            if depth_for(conn, a["asset_key"]):
                out.append(DepthOutcome(p.panel_id, asset_key=depth_for(conn, a["asset_key"])[0], reused=True))
                continue
            spent = total_spend(conn)
            if spent + estimate_cost(prices, "1K", 1) > spend_limit:
                out.append(DepthOutcome(p.panel_id, error=f"spend guard: ${spent:.2f} of IMAGE_SPEND_LIMIT_USD="
                                                         f"${spend_limit:.2f} used"))
                continue
            panel_id_db, mime = conn.execute("SELECT id, content_type FROM assets WHERE asset_key = %s",
                                             (a["asset_key"],)).fetchone()
            src = store.fetch(a["object_key"], tmp / f"{p.panel_id}.src")
            try:
                res = gemini.generate_image(model, DEPTH_PROMPT, [(src.read_bytes(), mime)], prices=prices,
                                            aspect_ratio="9:16", image_size="1K")
            except ProviderError as exc:
                conn.execute("""INSERT INTO panel_depths (panel_asset_id, model, est_cost_usd, outcome, error)
                                VALUES (%s, %s, %s, 'failed', %s)""", (panel_id_db, model, exc.cost, str(exc)[:1000]))
                if exc.status == 404:
                    raise ImageError(f"image model {model!r} isn't available; set IMAGE_MODEL in .env") from None
                if exc.kind in ("auth", "quota"):
                    raise
                out.append(DepthOutcome(p.panel_id, exc.cost, error=str(exc)))
                continue
            ext = EXTENSIONS.get(res.mime_type, "png")
            path = tmp / f"{a['asset_key']}-depth.{ext}"
            path.write_bytes(res.image)
            key = shared_key(env, "depth-maps", path.name)
            store.put_immutable(key, path, res.mime_type)
            provenance = {"origin": "generated_graphic", "created_by": "depth_maps", "tool": res.model,
                          "prompt_or_brief_ref": f"depth map of {a['asset_key']}", "source_refs": [a["asset_key"]]}
            with conn.transaction():
                depth_id = conn.execute(
                    """INSERT INTO assets (asset_key, kind, object_key, sha256, content_type, byte_size, provenance,
                                           created_by)
                       VALUES (%s, 'graphic', %s, %s, %s, %s, %s::jsonb, %s) RETURNING id""",
                    (f"{a['asset_key']}-DEPTH", key, sha256_file(path), res.mime_type, path.stat().st_size,
                     json.dumps(provenance), actor)).fetchone()[0]
                conn.execute("""INSERT INTO panel_depths (panel_asset_id, model, est_cost_usd, outcome, depth_asset_id)
                                VALUES (%s, %s, %s, 'generated', %s)""", (panel_id_db, res.model, res.cost_usd,
                                                                          depth_id))
            out.append(DepthOutcome(p.panel_id, res.cost_usd, f"{a['asset_key']}-DEPTH"))
    return out


def preview_inputs(conn, store: ObjectStore, episode_code: str, tmp: Path):
    """What a preview re-render needs, fetched into `tmp`: (storyboard, panels, depth maps, narration, cues).
    The approved panels of the current storyboard, their depth maps where made, Kristen's existing narration
    for each line and the cue positions of the newest animatic. Nothing is paid for."""
    from app.control.voice import current_voice
    from app.workers import live_render as lr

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
    panels, depth_files, audio = {}, {}, []
    for p in sb.panels:
        if p.panel_id not in approved:
            raise ImageError(f"{p.panel_id} has no approved image")
        a = approved[p.panel_id]
        panels[p.panel_id] = store.fetch(a["object_key"], tmp / f"panel_{p.panel_id}.png")
        d = depth_for(conn, a["asset_key"])
        if d:
            depth_files[p.panel_id] = store.fetch(d[2], tmp / f"depth_{p.panel_id}.png")
    for b in sb.beats:
        text = b.voiceover.strip()
        if text not in lines:
            raise ImageError(f"no narration yet for {b.beat_id}; render the animatic first")
        key, sha, seconds, akey = lines[text]
        audio.append(lr.BeatAudio(b.beat_id, store.fetch(key, tmp / f"{b.beat_id}.wav"), float(seconds), text,
                                  akey, sha))
    return sb, panels, depth_files, audio, cues


def parallax_preview(conn, store: ObjectStore, settings, gemini, *, episode_code: str, out_dir: Path,
                     actor: str) -> tuple[Path, list[DepthOutcome], float]:
    """Re-render the current storyboard with 2.5D parallax, as a preview file only (no render record, no
    approval). Reuses the approved panels, Kristen's existing narration for each line and the cue positions of
    the newest animatic; only missing depth maps are paid for. Returns (video, depth outcomes, seconds)."""
    import datetime as dt
    import shutil

    from app.adapters.vertex import ImagePrices
    from app.workers import live_render as lr

    prices = ImagePrices(settings.image_usd_per_mtok_in, settings.image_usd_per_mtok_out_text,
                         settings.image_usd_per_mtok_out_image)
    depths = make_depths(conn, store, gemini, env=settings.app_env.value, episode_code=episode_code,
                         model=settings.image_model, prices=prices, spend_limit=settings.image_spend_limit_usd,
                         actor=actor)
    settings.render_tmp_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=settings.render_tmp_dir, prefix="parallax-") as tmpdir:
        tmp = Path(tmpdir)
        sb, panels, depth_files, audio, cues = preview_inputs(conn, store, episode_code, tmp)
        media, _, checks, tl = lr.render_animatic(settings, sb, panels, audio, cues, tmp, name="parallax",
                                                  depths=depth_files)
        if not checks.passed:
            raise ImageError(f"preview failed its technical checks: {checks.errors}")
        out_dir.mkdir(parents=True, exist_ok=True)
        stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
        dest = out_dir / f"parallax-preview-{stamp}.mp4"
        shutil.copyfile(media, dest)
    return dest, depths, tl.total
