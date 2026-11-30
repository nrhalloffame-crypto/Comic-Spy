"""Station requests the render service carries out: drawing panel images (it alone holds the Vertex key) and
using a practice cut as the final cut (it can read ./build and writes renders).

The render worker calls run_next() whenever it has no job to run. A request is claimed with SKIP LOCKED, so two
render workers never take the same one; one that was left 'running' by a crash is failed after an hour so the
editor can ask again (the unique index allows one open request per Short and kind).
"""
from __future__ import annotations

import json
import logging

log = logging.getLogger("comic_spy.station")

STALE_MINUTES = 60


def claim(conn) -> tuple | None:
    with conn.transaction():
        conn.execute("""UPDATE station_tasks SET status = 'failed', finished_at = now(),
                               error = 'stopped without finishing (render service restarted?); ask again'
                        WHERE status = 'running' AND started_at < now() - make_interval(mins => %s)""",
                     (STALE_MINUTES,))
        row = conn.execute("""SELECT t.id, t.kind, t.args, e.episode_code, e.id, t.requested_by
                              FROM station_tasks t JOIN episodes e ON e.id = t.episode_id
                              WHERE t.status = 'queued' ORDER BY t.id LIMIT 1 FOR UPDATE OF t SKIP LOCKED""").fetchone()
        if row is None:
            return None
        conn.execute("UPDATE station_tasks SET status = 'running', started_at = now() WHERE id = %s", (row[0],))
    return row


def _settle(conn, task_id: int, status: str, result: dict | None, error: str | None, cost: float) -> None:
    conn.execute("""UPDATE station_tasks SET status = %s, result = %s::jsonb, error = %s, est_cost_usd = %s,
                           finished_at = now() WHERE id = %s""",
                 (status, json.dumps(result) if result is not None else None, error, round(cost, 4), task_id))


def run_panel_images(conn, settings, store, gemini, task_id: int, code: str, episode_id: int, args: dict,
                     actor: str) -> tuple[dict, float]:
    from app.adapters.vertex import ImagePrices
    from app.control.images import generate

    note_ids = [int(i) for i in args.get("note_ids") or []]
    notes = [r[0] for r in conn.execute("SELECT note FROM station_notes WHERE id = ANY(%s) AND episode_id = %s "
                                        "ORDER BY id", (note_ids, episode_id)).fetchall()] if note_ids else []
    prices = ImagePrices(settings.image_usd_per_mtok_in, settings.image_usd_per_mtok_out_text,
                         settings.image_usd_per_mtok_out_image)
    outcomes = generate(conn, store, gemini, env=settings.app_env.value, episode_code=code,
                        panels=args.get("panels") or None, model=settings.image_model, size=settings.image_size,
                        prices=prices, spend_limit=settings.image_spend_limit_usd,
                        max_attempts=settings.max_image_attempts_per_panel, actor=actor, editor_notes=notes)
    if note_ids and any(o.asset_key for o in outcomes):   # kept for next time if nothing was drawn
        conn.execute("""UPDATE station_notes SET used_by = %s, used_at = now()
                        WHERE id = ANY(%s) AND used_at IS NULL""", (f"panel images task {task_id}", note_ids))
    result = {"panels": [{"panel": o.panel_id, "attempt": o.attempt, "drawn": bool(o.asset_key),
                          "skipped": o.skipped, "error": o.error, "cost": round(o.cost, 4)} for o in outcomes]}
    return result, sum(o.cost for o in outcomes)


def run_next(connect, settings, store, gemini_factory=None) -> bool:
    """Run one queued request. ``connect()`` opens an autocommit connection (the worker's). Returns True if one
    ran. Never raises: failures are recorded on the request."""
    try:
        with connect() as conn:
            row = claim(conn)
            if row is None:
                return False
            task_id, kind, args, code, episode_id, actor = row
            args = json.loads(args) if isinstance(args, str) else (args or {})
            log.info("station task %s: %s for %s", task_id, kind, code)
            try:
                if kind == "panel_images":
                    gemini = (gemini_factory or _gemini)(settings)
                    result, cost = run_panel_images(conn, settings, store, gemini, task_id, code, episode_id, args,
                                                    actor)
                elif kind == "promote_practice":
                    from app.control.promote import promote

                    result, cost = promote(conn, store, settings, code, str(args.get("file") or ""), actor), 0.0
                else:
                    raise RuntimeError(f"unknown request kind {kind}")
                _settle(conn, task_id, "done", result, None, cost)
            except Exception as exc:   # record it for the editor; the worker keeps running
                log.warning("station task %s failed: %r", task_id, exc)
                _settle(conn, task_id, "failed", None, str(exc)[:1000], 0.0)
            return True
    except Exception as exc:   # e.g. the table doesn't exist yet on an older database
        log.debug("station tasks unavailable: %r", exc)
        return False


def _gemini(settings):
    from app.adapters.vertex import GeminiVertex, ServiceAccountToken

    if not settings.vertex_key_file:
        raise RuntimeError("VERTEX_KEY_FILE is not set in the render service")
    token = ServiceAccountToken(settings.vertex_key_file, timeout=60)
    return GeminiVertex(token, project=settings.google_cloud_project or "", location=settings.google_cloud_location,
                        timeout=settings.provider_timeout_seconds, usd_per_mtok_in=settings.gemini_usd_per_mtok_in,
                        usd_per_mtok_out=settings.gemini_usd_per_mtok_out)
