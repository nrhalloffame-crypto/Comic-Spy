"""Operator CLI: `comic-spy <group> <command>`.

Identity is proven by the database login in DATABASE_URL: each person and service connects
with its own login (`comic-spy access add`), PostgreSQL grants limit what each can do, and
approvals and audit entries record the connected login. OPERATOR_IDENTITY / --as only add a
human-readable label to audit entries.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import click

from app.config import REPO_ROOT, get_settings


def _identity(explicit: str | None) -> str:
    import getpass

    return explicit or get_settings().operator_identity or getpass.getuser()


def _echo_json(data) -> None:
    click.echo(json.dumps(data, indent=2, default=str))


@click.group()
def main() -> None:
    """Comic Spy production control."""


# --- config ------------------------------------------------------------------

@main.command("config")
def show_config() -> None:
    """Print validated settings with secrets redacted."""
    _echo_json(get_settings().redacted())


# --- database ----------------------------------------------------------------

@main.group()
def db() -> None:
    """Schema migrations."""


@db.command("migrate")
@click.option("--as", "actor", help="Identity recorded on applied migrations.")
def db_migrate(actor: str | None) -> None:
    """Apply pending migrations (uses MIGRATION_DATABASE_URL when set)."""
    import os

    from app.db import migrate

    url = os.environ.get("MIGRATION_DATABASE_URL") or get_settings().database_url
    applied = migrate(url, actor or get_settings().operator_identity or "migrator")
    click.echo("\n".join(f"applied {name}" for name in applied) or "schema is up to date")


@db.command("version")
def db_version() -> None:
    from app.db import current_version

    click.echo(current_version(get_settings().database_url) or "no migrations applied")


# --- slate -------------------------------------------------------------------

@main.group()
def slate() -> None:
    """Round 1 slate import and queue order."""


@slate.command("validate")
@click.argument("path", type=click.Path(exists=True, path_type=Path), required=False)
def slate_validate(path: Path | None) -> None:
    """Validate a slate file without touching the database."""
    from app.control.slate_import import load_slate

    doc, sha = load_slate(path or get_settings().slate_path)
    held = sum(e.source_hold for e in doc.episodes)
    click.echo(f"{doc.slate}: {len(doc.episodes)} Shorts, {len(doc.clips)} clips, {held} held · sha256 {sha[:12]}")


@slate.command("import")
@click.argument("path", type=click.Path(exists=True, path_type=Path), required=False)
@click.option("--as", "actor")
def slate_import_cmd(path: Path | None, actor: str | None) -> None:
    """Import the slate idempotently. Holds and started episodes are preserved."""
    from app.control.slate_import import import_slate
    from app.db import connect

    who = _identity(actor)
    with connect(get_settings().database_url) as conn:
        summary = import_slate(conn, path or get_settings().slate_path, who)
    _echo_json(summary)
    if summary["conflicts"]:
        sys.exit(2)


@slate.command("next")
@click.option("--limit", default=5, show_default=True)
def slate_next(limit: int) -> None:
    """Show the next eligible topics in playlist order (held topics skipped)."""
    from app.control.scheduler import next_topics
    from app.db import connect

    with connect(get_settings().database_url) as conn:
        for t in next_topics(conn, limit):
            click.echo(f"{t.queue_position:>3}  {t.episode_code}  {t.publisher} · {t.character}  {t.topic}")


@slate.command("resolve-hold")
@click.argument("episode_code")
@click.option("--reason", required=True, help="e.g. 'Prime Video approved as an exception by the lead'")
@click.option("--as", "actor")
def slate_resolve_hold(episode_code: str, reason: str, actor: str | None) -> None:
    from app.db import connect

    with connect(get_settings().database_url) as conn:
        conn.execute("SELECT resolve_hold(%s, %s, %s)", (episode_code, _identity(actor), reason))
    click.echo(f"hold released for {episode_code}")


@main.command("seed")
@click.option("--slate", "slate_path", type=click.Path(exists=True, path_type=Path))
@click.option("--as", "actor")
def seed_cmd(slate_path: Path | None, actor: str | None) -> None:
    """Initialize pilot data: slate, Kristen references and rights records, test narration, provider mocks."""
    from app.adapters.storage import store_from_settings
    from app.control.seed import seed
    from app.db import connect

    settings = get_settings()
    with connect(settings.database_url, autocommit=True) as conn:
        report = seed(conn, store_from_settings(settings), settings, _identity(actor), slate_path)
    s = report.slate
    click.echo(f"slate: {s['episodes_inserted']} inserted, {s['episodes_unchanged']} unchanged, "
               f"{s['holds_created']} holds created, {len(s['conflicts'])} conflicts")
    for a in report.assets:
        state = "new" if a["registered"] else "exists"
        click.echo(f"  {state:<6} {a['asset_key']:<44} sha {a['sha256']}"
                   + (f"  clearance: {a['clearance']}" if a["clearance"] else ""))


# --- storage -----------------------------------------------------------------

@main.group()
def storage() -> None:
    """Private media storage."""


@storage.command("init")
@click.option("--wait", default=60, show_default=True, help="Seconds to wait for the storage server.")
def storage_init(wait: int) -> None:
    """Create the private, versioned bucket if needed (idempotent)."""
    from app.adapters.storage import store_from_settings

    click.echo(store_from_settings(get_settings()).ensure_bucket(wait))


@storage.command("check")
def storage_check() -> None:
    """Verify private storage is reachable and writable."""
    from app.adapters.storage import store_from_settings

    store_from_settings(get_settings()).readiness()
    click.echo("storage ready")


@storage.command("gc")
@click.option("--older-than-days", default=7, show_default=True, help="Retention for unreferenced objects.")
@click.option("--apply", is_flag=True, help="Delete the listed objects (default: only list them).")
@click.option("--as", "actor")
def storage_gc(older_than_days: int, apply: bool, actor: str | None) -> None:
    """Find (and with --apply delete) episode objects that no record refers to."""
    from app.adapters.storage import store_from_settings
    from app.control.storage_gc import gc
    from app.db import connect

    settings = get_settings()
    with connect(settings.database_url, autocommit=True) as conn:
        rep = gc(conn, store_from_settings(settings), settings.app_env.value, older_than_days, apply, _identity(actor))
    for key, age in rep.candidates:
        click.echo(f"{'deleted' if apply else 'would delete'}  {key}  (age {age})")
    click.echo(f"scanned {rep.scanned}: {rep.referenced} referenced, {rep.too_recent} newer than "
               f"{older_than_days} days, {len(rep.candidates)} unreferenced"
               + ("" if apply or not rep.candidates else " — rerun with --apply to delete"))


@main.command("approvals")
@click.option("--episode")
def approvals_cmd(episode: str | None) -> None:
    """Approvals, and why any were invalidated."""
    from app.db import connect

    sql = "SELECT * FROM approval_status" + (" WHERE episode_code = %s" if episode else "") + " ORDER BY approval_id"
    with connect(get_settings().database_url) as conn:
        for code, aid, rid, sha, who, at, inv_at, reason in conn.execute(sql, (episode,) if episode else ()).fetchall():
            state = f"INVALIDATED {inv_at:%Y-%m-%d %H:%M}: {reason}" if inv_at else "active"
            click.echo(f"{aid:>4}  {code}  render {rid}  sha {sha[:12]}  by {who}  {state}")


@storage.command("seed-references")
@click.option("--as", "actor")
def storage_seed_references(actor: str | None) -> None:
    """Upload Kristen's approved reference poses and register them as shared assets."""
    from app.adapters.storage import ObjectExists, sha256_file, shared_key, store_from_settings
    from app.db import connect

    settings, who = get_settings(), _identity(actor)
    store = store_from_settings(settings)
    with connect(settings.database_url) as conn:
        for image in sorted((REPO_ROOT / "tests" / "fixtures" / "kristen").glob("*.png")):
            key = shared_key(settings.app_env.value, "kristen", image.name)
            try:
                obj = store.put_immutable(key, image, "image/png")
                digest, size = obj.sha256, obj.byte_size
            except ObjectExists:
                digest, size = sha256_file(image), image.stat().st_size
            conn.execute(
                """INSERT INTO assets (asset_key, kind, object_key, sha256, content_type, byte_size, provenance, created_by)
                   VALUES (%s, 'kristen_reference', %s, %s, 'image/png', %s, %s, %s)
                   ON CONFLICT (asset_key) DO NOTHING""",
                (f"KRISTEN-{image.stem.upper().replace('_', '-')}", key, digest, size,
                 json.dumps({"origin": "kristen_reference", "created_by": "content_formatting_guide"}), who),
            )
            click.echo(f"{key}  {digest[:12]}")
        conn.commit()


# --- render ------------------------------------------------------------------

@main.group()
def render() -> None:
    """Render process."""


@render.command("fixture")
@click.option("--out", type=click.Path(path_type=Path), default=Path("build/fixture"), show_default=True)
def render_fixture(out: Path) -> None:
    """Render and probe the five-panel fixture preview."""
    from app.workers.render import ffmpeg_build, render_fixture_preview

    settings = get_settings()
    media, captions, checks = render_fixture_preview(settings, REPO_ROOT / "tests" / "fixtures" / "kristen", out)
    _echo_json({"media": str(media), "captions": str(captions), "ffmpeg": ffmpeg_build(settings),
                "checks": checks.model_dump()})
    if not checks.passed:
        sys.exit(1)


def _newest_job(conn, code: str, stage: str):
    """The stage's newest job; for animatic and render, the one built from the current storyboard revision."""
    current = "AND j.input_revision_id = e.current_storyboard_revision_id" if stage in ("animatic", "render") else ""
    return conn.execute(f"""SELECT j.id, j.status, j.blocked_owner, coalesce(j.blocked_detail, j.failure_reason)
                            FROM jobs j JOIN episodes e ON e.id = j.episode_id
                            WHERE e.episode_code = %s AND j.stage = %s {current}
                            ORDER BY j.created_at DESC LIMIT 1""", (code, stage)).fetchone()


def _script_pending(conn, code: str) -> bool:
    return conn.execute("""SELECT 1 FROM jobs j JOIN episodes e ON e.id = j.episode_id WHERE e.episode_code = %s
                           AND j.stage = 'script' AND j.status IN ('queued', 'claimed', 'retry_wait')""",
                        (code,)).fetchone() is not None


@render.command("animatic")
@click.argument("episode_code")
@click.option("--as", "actor")
def render_animatic(episode_code: str, actor: str | None) -> None:
    """Start (or restart) the episode's animatic: re-queues its newest animatic job if it's blocked."""
    from app.control.queue import retry
    from app.db import connect

    with connect(get_settings().database_url) as conn:
        job = _newest_job(conn, episode_code, "animatic")
        if job is None and _script_pending(conn, episode_code):
            click.echo("the storyboard is being updated; its animatic is queued as soon as that's done")
            return
        if job is None:
            raise click.ClickException(f"{episode_code} has no animatic job for its current storyboard; it's "
                                       "queued when the storyboard is ready for production")
        job_id, status, owner, detail = job
        if status in ("blocked", "exhausted", "cancelled"):
            retry(conn, job_id, _identity(actor))
            click.echo(f"animatic job {job_id} re-queued (it was {status}: {detail})")
        elif status == "succeeded":
            click.echo(f"animatic job {job_id} already succeeded; fetch it with: cs render fetch {episode_code}")
        else:
            click.echo(f"animatic job {job_id} is {status}")


@render.command("parallax-preview")
@click.argument("episode_code")
@click.option("--as", "actor")
def render_parallax_preview(episode_code: str, actor: str | None) -> None:
    """Test 2.5D parallax: depth maps for the approved panels (about $0.07 each, made once), then a preview
    video in build/renders/<code>/ with the same panels, narration and cues. Runs in the render service."""
    from app.adapters.http import ProviderError
    from app.adapters.storage import store_from_settings
    from app.adapters.vertex import GeminiVertex, ServiceAccountToken
    from app.control.depth import parallax_preview
    from app.control.images import ImageError
    from app.db import connect

    s = get_settings()
    if not s.vertex_key_file:
        raise click.ClickException("VERTEX_KEY_FILE is not set; run this in the render service "
                                   "(scripts/parallax_preview.sh)")
    gemini = GeminiVertex(ServiceAccountToken(s.vertex_key_file, timeout=60), project=s.google_cloud_project or "",
                          location=s.google_cloud_location, timeout=s.provider_timeout_seconds,
                          usd_per_mtok_in=s.gemini_usd_per_mtok_in, usd_per_mtok_out=s.gemini_usd_per_mtok_out)
    try:
        with connect(s.database_url, autocommit=True) as conn:
            dest, depths, seconds = parallax_preview(conn, store_from_settings(s), s, gemini,
                                                     episode_code=episode_code,
                                                     out_dir=REPO_ROOT / "build" / "renders" / episode_code,
                                                     actor=_identity(actor))
    except (ImageError, ProviderError) as exc:
        raise click.ClickException(str(exc)) from None
    for d in depths:
        state = "reused" if d.reused else (f"FAILED - {d.error}" if d.error else "made")
        click.echo(f"{d.panel_id}: depth map {state}" + (f"  (~${d.cost:.4f})" if d.cost else ""))
    rel = dest.relative_to(REPO_ROOT) if dest.is_relative_to(REPO_ROOT) else dest
    click.echo(f"preview ({seconds:.1f}s), not a release candidate · watch it with: open {rel}")


@render.command("veo-preview")
@click.argument("episode_code")
@click.option("--panel", "panels", multiple=True, type=click.Choice(["P1", "P2", "P3", "P4", "P5"]),
              help="Animate only these panels (default: all five); the rest use parallax or the push-in")
@click.option("--seconds", type=click.Choice(["4", "6", "8"]), default="8", show_default=True)
@click.option("--as", "actor")
def render_veo_preview(episode_code: str, panels: tuple[str, ...], seconds: str, actor: str | None) -> None:
    """Test Veo-animated panels (about $0.08 per second of clip, made once), then a preview video in
    build/renders/<code>/ with the same narration and cues. Runs in the render service."""
    from app.adapters.http import ProviderError, post_json
    from app.adapters.storage import store_from_settings
    from app.adapters.vertex import ServiceAccountToken, animate_image
    from app.control.clips import veo_preview
    from app.control.images import ImageError
    from app.db import connect

    s = get_settings()
    if not s.vertex_key_file:
        raise click.ClickException("VERTEX_KEY_FILE is not set; run this in the render service "
                                   "(scripts/veo_preview.sh)")
    token = ServiceAccountToken(s.vertex_key_file, timeout=60)

    def animate(image, mime, prompt, secs):
        return animate_image(post_json, token, project=s.google_cloud_project or "", location=s.video_location,
                             model=s.video_model, image=image, mime=mime, prompt=prompt, seconds=secs,
                             usd_per_second=s.video_usd_per_second, resolution=s.video_resolution,
                             timeout=s.provider_timeout_seconds)

    try:
        with connect(s.database_url, autocommit=True) as conn:
            dest, clips, total = veo_preview(conn, store_from_settings(s), s, animate, episode_code=episode_code,
                                             panels=list(panels) or ["P1", "P2", "P3", "P4", "P5"],
                                             seconds=int(seconds),
                                             out_dir=REPO_ROOT / "build" / "renders" / episode_code,
                                             actor=_identity(actor))
    except (ImageError, ProviderError) as exc:
        raise click.ClickException(str(exc)) from None
    for c in clips:
        state = "reused" if c.reused else (f"FAILED - {c.error}" if c.error else "animated")
        click.echo(f"{c.panel_id}: clip {state}" + (f"  (~${c.cost:.2f})" if c.cost else ""))
    rel = dest.relative_to(REPO_ROOT) if dest.is_relative_to(REPO_ROOT) else dest
    click.echo(f"preview ({total:.1f}s), not a release candidate · watch it with: open {rel}")


@render.command("approve")
@click.argument("episode_code")
@click.option("--as", "actor")
def render_approve(episode_code: str, actor: str | None) -> None:
    """Editor: approve the animatic you watched (the newest one for the current storyboard). This clears its
    narration for production and starts the final cut, which reuses that narration and those cue positions."""
    from app.control.approvals import ApprovalError, approve_newest_animatic
    from app.db import connect

    with connect(get_settings().database_url) as conn:
        try:
            r = approve_newest_animatic(conn, episode_code, _identity(actor))
        except ApprovalError as exc:
            raise click.ClickException(str(exc)) from None
    click.echo(f"animatic render {r['render_id']} approved (sha256 {r['sha256'][:12]}…); "
               f"narration lines cleared: {r['narration_cleared']}")
    if r["final_job_status"] == "requeued":
        click.echo(f"final cut job {r['final_job']} re-queued")
    elif r["final_job"]:
        click.echo(f"final cut job {r['final_job']} is {r['final_job_status']}")
    else:
        click.echo("the final cut is queued after Editorial's animatic check")


@render.command("use-practice")
@click.argument("episode_code")
@click.argument("file")
@click.option("--as", "actor")
def render_use_practice(episode_code: str, file: str, actor: str | None) -> None:
    """Make a practice video (build/renders/<code>/practice-*.mp4) the Short's final cut, unchanged, and queue
    Agent 4's final review. Runs in the render service. scripts/use_practice_cut.sh wraps it."""
    from app.adapters.storage import store_from_settings
    from app.control.promote import PromoteError, promote
    from app.db import connect

    settings = get_settings()
    with connect(settings.database_url, autocommit=True) as conn:
        try:
            r = promote(conn, store_from_settings(settings), settings, episode_code, Path(file).name,
                        _identity(actor))
        except PromoteError as exc:
            raise click.ClickException(str(exc)) from None
    click.echo(r["message"])


@render.command("wait")
@click.argument("episode_code")
@click.option("--stage", default="animatic", show_default=True)
@click.option("--timeout", default=900, show_default=True, help="Seconds")
def render_wait(episode_code: str, stage: str, timeout: int) -> None:
    """Wait for the episode's newest job of a stage to finish; exits 1 unless it succeeded."""
    from app.db import connect

    deadline, last = time.monotonic() + timeout, None
    while True:
        with connect(get_settings().database_url) as conn:
            job = _newest_job(conn, episode_code, stage)
            writing = job is None and _script_pending(conn, episode_code)
        if writing:   # the storyboard edit is still being applied; its animatic is queued right after
            if last != "script":
                click.echo("waiting for the storyboard edit to be applied")
                last = "script"
            if time.monotonic() > deadline:
                raise click.ClickException(f"the storyboard is still being written after {timeout}s")
            time.sleep(5)
            continue
        if job is None:
            raise click.ClickException(f"{episode_code} has no {stage} job for its current storyboard")
        job_id, status, owner, detail = job
        if status != last:
            click.echo(f"{stage} job {job_id}: {status}")
            last = status
        if status in ("succeeded", "blocked", "exhausted", "cancelled", "failed"):   # finished, one way or another
            break
        if time.monotonic() > deadline:
            raise click.ClickException(f"still {status} after {timeout}s; check `cs jobs list --episode {episode_code}`")
        time.sleep(5)
    if status != "succeeded":
        raise click.ClickException(f"{stage} job {job_id} {status}" + (f" ({owner}): {detail}" if detail else ""))
    click.echo(f"{stage} job {job_id} finished")


@render.command("fetch")
@click.argument("episode_code")
@click.option("--kind", type=click.Choice(["animatic", "final"]), default="animatic", show_default=True)
@click.option("--out", type=click.Path(path_type=Path), default=None, help="Default: build/renders/<EPISODE_CODE>")
def render_fetch(episode_code: str, kind: str, out: Path | None) -> None:
    """Copy the episode's newest render of a kind to your Mac to watch."""
    from app.adapters.storage import store_from_settings
    from app.db import connect

    s = get_settings()
    out = out or REPO_ROOT / "build" / "renders" / episode_code
    with connect(s.database_url) as conn:
        row = conn.execute("""SELECT r.id, d.revision, a.object_key, r.checks->>'duration_seconds'
                              FROM renders r JOIN episodes e ON e.id = r.episode_id
                              JOIN assets a ON a.id = r.media_asset_id
                              JOIN document_revisions d ON d.id = r.storyboard_revision_id
                              WHERE e.episode_code = %s AND r.kind = %s ORDER BY r.id DESC LIMIT 1""",
                           (episode_code, kind)).fetchone()
    if row is None:
        raise click.ClickException(f"{episode_code} has no {kind} yet")
    render_id, revision, key, seconds = row
    out.mkdir(parents=True, exist_ok=True)
    dest = out / f"{kind}-r{revision}-render{render_id}.mp4"
    if not dest.exists():
        store_from_settings(s).fetch(key, dest)
    rel = dest.relative_to(REPO_ROOT) if dest.is_relative_to(REPO_ROOT) else dest
    click.echo(f"{kind} render {render_id} ({float(seconds or 0):.1f}s) · watch it with: open {rel}")


# --- workers and jobs ----------------------------------------------------------

def _runner_parts():
    from app.adapters.storage import store_from_settings
    from app.db import connect

    settings = get_settings()
    return (lambda: connect(settings.database_url, autocommit=True)), settings, store_from_settings(settings)


@main.group()
def worker() -> None:
    """Run stage workers."""


@worker.command("run")
@click.option("--role", type=click.Choice(["production", "render", "publisher"]), default="production",
              show_default=True, help="Which process this is. Each role runs only its own stages.")
@click.option("--stage", "stages", multiple=True, help="Limit to some of this role's stages.")
@click.option("--publisher", is_flag=True, help="Shorthand for --role publisher.")
@click.option("--once", is_flag=True, help="Run at most one job.")
@click.option("--until-idle", is_flag=True, help="Run until no job is runnable, then exit.")
@click.option("--poll", default=5.0, show_default=True, help="Seconds between polls when running continuously.")
def worker_run(role: str, stages: tuple[str, ...], publisher: bool, once: bool, until_idle: bool, poll: float) -> None:
    """Claim and run jobs for one role: production, render (FFmpeg) or the isolated publisher."""
    import logging
    import time

    from app.workers.base import run_one
    from app.workers.registry import ROLES

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    role = "publisher" if publisher else role
    handlers = ROLES[role]
    wanted = list(stages) or list(handlers)
    if unknown := [s for s in wanted if s not in handlers]:
        owner = {s: r for r, h in ROLES.items() for s in h}
        raise click.UsageError("; ".join(f"'{s}' runs in the {owner.get(s, '?')} role" for s in unknown))
    connect, settings, store = _runner_parts()
    ran = 0
    while True:
        c = run_one(connect, settings, store, handlers, wanted)
        if c is not None:
            ran += 1
            if once:
                break
            continue
        if once or until_idle:
            break
        # The render service also carries out the Production Station's drawing requests (it holds the Vertex key).
        if role == "render" and not stages:
            from app.station.tasks import run_next

            if run_next(connect, settings, store):
                continue
        time.sleep(poll)
    click.echo(f"{role}: ran {ran} job(s)")


@main.group()
def jobs() -> None:
    """Job status and operator retries."""


@jobs.command("list")
@click.option("--episode")
@click.option("--limit", default=30, show_default=True)
def jobs_list(episode: str | None, limit: int) -> None:
    from app.control.queue import status
    from app.db import connect

    with connect(get_settings().database_url) as conn:
        for job_id, code, stage, st, inp, n, mx, owner, detail in status(conn, episode, limit):
            extra = f"  -> {owner}: {detail}" if owner or detail else ""
            click.echo(f"{job_id:>5}  {code}  {stage:<19} {st:<10} {inp:<14} attempts {n}/{mx}{extra}")


@jobs.command("retry")
@click.argument("job_id", type=int)
@click.option("--as", "actor")
def jobs_retry(job_id: int, actor: str | None) -> None:
    """Re-queue a blocked or exhausted job by ID (attempt history is kept)."""
    from app.control.queue import retry
    from app.db import connect

    with connect(get_settings().database_url) as conn:
        retry(conn, job_id, _identity(actor))
    click.echo(f"job {job_id} re-queued")


@main.command("schedule")
@click.option("--max-in-progress", default=3, show_default=True)
def schedule_tick(max_in_progress: int) -> None:
    """Queue research for the next eligible topics (held topics are skipped)."""
    from app.control.scheduler import tick
    from app.db import connect

    with connect(get_settings().database_url) as conn:
        queued = tick(conn, max_in_progress)
    click.echo("queued: " + (", ".join(queued) if queued else "nothing"))


@main.group()
def scheduler() -> None:
    """The scheduler process."""


@scheduler.command("run")
@click.option("--once", is_flag=True, help="One heartbeat/assignment pass, then exit.")
def scheduler_run(once: bool) -> None:
    """Heartbeat continuously; when auto-assign is on, queue research for eligible topics."""
    from app.control.scheduler import run_loop
    from app.db import connect

    url = get_settings().database_url
    run_loop(lambda: connect(url, autocommit=True), once=once)
    click.echo("scheduler pass complete")


# --- access ------------------------------------------------------------------------

@main.group()
def access() -> None:
    """Database logins for people and services (run with MIGRATION_DATABASE_URL)."""


def _owner_url() -> str:
    import os

    return os.environ.get("MIGRATION_DATABASE_URL") or get_settings().database_url


@access.command("add")
@click.argument("login")
@click.option("--role", "roles", multiple=True, required=True,
              type=click.Choice(["reader", "worker", "publisher", "scheduler", "operator", "editor"]))
@click.option("--password-env", help="Read the password from this environment variable instead of generating one.")
def access_add(login: str, roles: tuple[str, ...], password_env: str | None) -> None:
    """Create or update a login and grant roles. A generated password is printed once."""
    import os

    from app.control.access import add_login
    from app.db import connect

    supplied = os.environ.get(password_env) if password_env else None
    if password_env and not supplied:
        raise click.UsageError(f"{password_env} is empty")
    with connect(_owner_url(), autocommit=True) as conn:
        password = add_login(conn, login, list(roles), supplied)
    click.echo(f"{login}: {', '.join(roles)}" + ("" if supplied else f"\npassword (shown once): {password}"))


@access.command("list")
def access_list() -> None:
    from app.control.access import list_logins
    from app.db import connect

    with connect(_owner_url()) as conn:
        for login, groups in list_logins(conn):
            click.echo(f"{login:<24} {', '.join(groups)}")


@access.command("whoami")
def access_whoami() -> None:
    """The login this CLI is connected as and its roles."""
    from app.control.access import whoami
    from app.db import connect

    with connect(get_settings().database_url) as conn:
        user, roles = whoami(conn)
    click.echo(f"{user}: {', '.join(roles) or 'no Comic Spy roles'}")


# --- approval --------------------------------------------------------------------

@main.command("pending")
def pending() -> None:
    """Final cuts that passed Editorial and wait for the editor's approval."""
    from app.adapters.storage import store_from_settings
    from app.control.approvals import awaiting_approval
    from app.db import connect

    settings = get_settings()
    store = store_from_settings(settings)
    with connect(settings.database_url) as conn:
        rows = awaiting_approval(conn)
    for code, render_id, sha, key in rows:
        click.echo(f"{code}  render {render_id}  sha256 {sha}\n    preview: "
                   f"{store.preview_url(key, settings.preview_url_ttl_seconds)}")
    if not rows:
        click.echo("nothing waiting for approval")


@main.command("approve")
@click.argument("episode_code")
@click.option("--render", "render_id", type=int, required=True)
@click.option("--sha256", "sha", required=True, help="The checksum shown by `comic-spy pending`.")
@click.option("--title", default=None, help="The YouTube title you picked (default: Agent 2's first option).")
def approve_cmd(episode_code: str, render_id: int, sha: str, title: str | None) -> None:
    """Approve the exact final cut as the connected editor login and queue the private upload."""
    from app.control.approvals import ApprovalError, approve, release_channel
    from app.db import connect

    settings = get_settings()
    with connect(settings.database_url) as conn:
        try:
            channel = release_channel(conn, settings, episode_code)
        except ApprovalError as exc:
            raise click.UsageError(str(exc)) from None
        _echo_json(approve(conn, episode_code, render_id, sha, channel, title=title))


# --- trace -------------------------------------------------------------------------

# --- research (Agent 1, live) ----------------------------------------------------

@main.group()
def research() -> None:
    """Live research: start an episode, read its brief, confirm or reject claims first-hand."""


def _research_call(fn):
    from app.control.research import ResearchCommandError

    try:
        return fn()
    except ResearchCommandError as exc:
        raise click.ClickException(str(exc)) from None


@research.command("start")
@click.argument("episode_code")
def research_start(episode_code: str) -> None:
    """Mark an eligible episode LIVE (real Claude + Firecrawl) and queue its research job."""
    from app.control.research import start_live
    from app.db import connect

    with connect(get_settings().database_url) as conn:
        job = _research_call(lambda: start_live(conn, episode_code))
    click.echo(f"{episode_code} is live; queued research job {job}")


@research.command("rerun")
@click.argument("episode_code")
@click.option("--as", "actor")
def research_rerun(episode_code: str, actor: str | None) -> None:
    """Research a live episode again from the approved sources (the old brief is kept in history)."""
    from app.control.research import rerun_research
    from app.db import connect

    with connect(get_settings().database_url) as conn:
        job = _research_call(lambda: rerun_research(conn, episode_code, _identity(actor)))
    click.echo(f"{episode_code}: research job {job} re-queued for a fresh run")


@research.command("show")
@click.argument("episode_code")
@click.option("--json", "as_json", is_flag=True)
def research_show(episode_code: str, as_json: bool) -> None:
    """Show the current research brief and what still needs a first-hand check."""
    from app.control.research import current_brief, decisions_for, format_brief
    from app.db import connect

    with connect(get_settings().database_url) as conn:
        cb = _research_call(lambda: current_brief(conn, episode_code))
        if as_json:
            _echo_json(cb.brief.model_dump(mode="json"))
            return
        click.echo(format_brief(cb, decisions_for(conn, cb)))


def _after_decision(conn, cb, open_claims, actor) -> None:
    from app.control.research import requeue_research

    if open_claims:
        click.echo(f"still to decide: {', '.join(open_claims)}")
        return
    job = requeue_research(conn, cb, actor)
    click.echo(f"every open claim has a decision; research job {job} re-queued to merge them"
               if job else "every open claim has a decision; no blocked research job found to re-queue")


@research.command("confirm")
@click.argument("episode_code")
@click.option("--claim", "claim_key", required=True, help="Claim ID, e.g. CS-001-C01")
@click.option("--release", required=True, help="Release or cut you watched, e.g. 'Movieclips upload of the 2002 theatrical cut'")
@click.option("--start", "screen_start", required=True, help="Timestamp where the moment starts, e.g. 0:41")
@click.option("--end", "screen_end", help="Timestamp where it ends")
@click.option("--screen-shows", required=True, help="What you saw on screen, in one sentence")
@click.option("--comic-from-sources", is_flag=True,
              help="Verify the comic side from the brief's quoted sources (2+ websites, 1+ publisher/database) "
                   "instead of a page you checked")
@click.option("--page", "comic_page", help="Comic page you checked (not needed with --comic-from-sources)")
@click.option("--panel", "comic_panel", help="Panel on that page")
@click.option("--comic-shows", help="What the comic shows, in one sentence, in your own words")
@click.option("--note")
@click.option("--as", "actor")
def research_confirm(episode_code, claim_key, release, screen_start, screen_end, screen_shows, comic_from_sources,
                     comic_page, comic_panel, comic_shows, note, actor) -> None:
    """Editor: confirm a claim. You check the scene first-hand; the comic side is either a page you checked
    or, with --comic-from-sources, the brief's quoted sources."""
    from app.control.research import record_decision
    from app.db import connect

    if not comic_from_sources and not (comic_page and comic_shows):
        raise click.UsageError("give --page and --comic-shows, or use --comic-from-sources")
    with connect(get_settings().database_url) as conn:
        cb, open_claims = _research_call(lambda: record_decision(
            conn, episode_code, claim_key, "confirmed", screen_release=release, screen_start=screen_start,
            screen_end=screen_end, screen_shows=screen_shows, comic_page=comic_page, comic_panel=comic_panel,
            comic_shows=comic_shows, note=note,
            comic_basis="sources" if comic_from_sources else "firsthand"))
        click.echo(f"{claim_key} confirmed" + (" (comic side from sources)" if comic_from_sources else ""))
        _after_decision(conn, cb, open_claims, _identity(actor))


@research.command("reject")
@click.argument("episode_code")
@click.option("--claim", "claim_key", required=True)
@click.option("--note", required=True, help="Why it doesn't hold up first-hand")
@click.option("--as", "actor")
def research_reject(episode_code, claim_key, note, actor) -> None:
    """Editor: record that a claim does not hold up when checked first-hand."""
    from app.control.research import record_decision
    from app.db import connect

    with connect(get_settings().database_url) as conn:
        cb, open_claims = _research_call(lambda: record_decision(conn, episode_code, claim_key, "rejected", note=note))
        click.echo(f"{claim_key} rejected")
        _after_decision(conn, cb, open_claims, _identity(actor))


@main.group()
def storyboard() -> None:
    """Read Agent 2's storyboards."""


@storyboard.command("show")
@click.argument("episode_code")
@click.option("--json", "as_json", is_flag=True)
def storyboard_show(episode_code: str, as_json: bool) -> None:
    """Show the current storyboard: Kristen's lines, the five panels, timed beats and evidence."""
    from app.contracts.handoffs import Storyboard
    from app.db import connect

    with connect(get_settings().database_url) as conn:
        row = conn.execute("""SELECT r.revision, r.handoff_status, r.content FROM episodes e
                              JOIN document_revisions r ON r.id = e.current_storyboard_revision_id
                              WHERE e.episode_code = %s""", (episode_code,)).fetchone()
    if row is None:
        raise click.ClickException(f"{episode_code} has no storyboard yet")
    if as_json:
        _echo_json(row[2])
        return
    sb = Storyboard.model_validate(row[2])
    click.echo(f"{sb.episode_code} · storyboard revision {row[0]} · {row[1].upper()} · {sb.format_id.value if sb.format_id else '-'}"
               f" · {sb.target_duration:g}s · playbook {sb.playbook_version}")
    click.echo(f"Screen: {sb.screen_release}\nComic:  {sb.comic_issue} ({sb.comic_continuity})")
    click.echo(f"Titles: {' | '.join(sb.editorial.title_options)}\n")
    for p in sb.panels:
        who = f" · Kristen ({p.kristen_pose.value})" if p.kristen_pose else ""
        click.echo(f"[{p.panel_id}] {p.purpose.replace('_', ' ')}{who}" + (f" · {', '.join(p.claim_ids)}" if p.claim_ids else ""))
        if p.kristen_line:
            click.echo(f"  Kristen: {p.kristen_line}")
        if p.source_labels:
            click.echo(f"  Labels: {' / '.join(p.source_labels)}" + (f" · {p.reconstruction_label}" if p.reconstruction_label else ""))
        click.echo(f"  Art: {p.illustration_direction}")
    click.echo("\nBeats:")
    for b in sb.beats:
        click.echo(f"  {b.beat_id} {b.panel_id} {b.short.start:>4.1f}–{b.short.end:<4.1f}s  {b.voiceover}")
        if b.graphic_instructions:
            click.echo(f"       visual: {b.graphic_instructions}")
    if sb.references_used:
        click.echo("\nTechniques: " + "; ".join(f"{r.reference_id} on {r.beat_id} ({r.technique})" for r in sb.references_used))
    click.echo("\nEvidence:")
    for e in sb.evidence:
        click.echo(f"  {e.claim_id} ({e.kind}): {e.script_line}")


@storyboard.command("revise")
@click.argument("episode_code")
@click.option("--note", "notes", multiple=True, required=True,
              help="What to change; repeat --note for several points")
@click.option("--as", "actor")
def storyboard_revise(episode_code: str, notes: tuple[str, ...], actor: str | None) -> None:
    """Editor: send the current storyboard back to Agent 2 with notes (the old revision is kept)."""
    from app.control.storyboards import StoryboardError, request_revision
    from app.db import connect

    note = "\n".join(f"- {n.strip()}" for n in notes) if len(notes) > 1 else notes[0]
    with connect(get_settings().database_url) as conn:
        try:
            revision, job, cancelled = request_revision(conn, episode_code, note, _identity(actor))
        except StoryboardError as exc:
            raise click.ClickException(str(exc)) from None
    click.echo(f"notes recorded on {episode_code} storyboard revision {revision}; Agent 2 job {job} queued"
               + (f"; cancelled jobs built on the old revision: {cancelled}" if cancelled else ""))
    click.echo(f"check in a minute or two with: comic-spy storyboard show {episode_code}")


@storyboard.command("edit")
@click.argument("episode_code")
@click.option("--replace", "edits", nargs=2, multiple=True, required=True, metavar="FIND REPLACE",
              help="Exact text to change, everywhere it appears (art directions excepted); repeat for several")
@click.option("--as", "actor")
def storyboard_edit(episode_code: str, edits: tuple[tuple[str, str], ...], actor: str | None) -> None:
    """Editor: change wording exactly, with no rewrite. Approved panel images carry over."""
    from app.control.storyboards import StoryboardError, request_edits
    from app.db import connect

    with connect(get_settings().database_url) as conn:
        try:
            revision, job, cancelled, counts = request_edits(conn, episode_code, list(edits), _identity(actor))
        except StoryboardError as exc:
            raise click.ClickException(str(exc)) from None
    for (find, repl), n in zip(edits, counts):
        click.echo(f"  {find!r} -> {repl!r}  ({n} place{'s' if n != 1 else ''})")
    click.echo(f"edits recorded on {episode_code} storyboard revision {revision}; job {job} applies them "
               "(no rewrite), then the animatic is queued")


# --- reference library (Format Playbook: inspiration Shorts) ------------------------

@main.group()
def references() -> None:
    """Study the inspiration Shorts and review the technique moments they yield."""


def _ref_call(fn):
    from app.control.references import ReferenceError

    try:
        return fn()
    except ReferenceError as exc:
        raise click.ClickException(str(exc)) from None


@references.command("direct")
@click.argument("urls", nargs=-1, required=True)
@click.option("--fps", default=4.0, show_default=True, help="Frames per second Gemini samples")
@click.option("--max-cost", default=3.0, show_default=True, help="Stop after this much spend (USD)")
@click.option("--redo", is_flag=True, help="Study again even if a breakdown exists")
def references_direct(urls: tuple[str, ...], fps: float, max_cost: float, redo: bool) -> None:
    """A film director's shot-by-shot study of YouTube Shorts (Gemini watches them); writes
    build/render3d/direct/<id>.json. Runs in the render service (scripts/director_study.sh)."""
    from app.control.director import study

    s, _, gemini = _pose_clients()
    out = REPO_ROOT / "build" / "render3d" / "direct"
    for r in study(gemini, s.reference_model, list(urls), out, fps=fps, max_cost=max_cost, redo=redo):
        click.echo(f"{r['id']}: {r['status']}  (~${r['cost']:.3f})")


@references.command("study")
@click.option("--only", multiple=True, help="Study only these sources, e.g. --only CS-REF-01")
def references_study(only: tuple[str, ...]) -> None:
    """Gemini watches each CS-REF Short in the Format Playbook (runs in the render service, which holds the
    Vertex key) and records a style guide plus proposed moments for review."""
    from app.adapters.http import ProviderError
    from app.adapters.vertex import GeminiVertex, ServiceAccountToken
    from app.control.references import study
    from app.db import connect

    s = get_settings()
    if not s.vertex_key_file:
        raise click.ClickException("VERTEX_KEY_FILE is not set; run this in the render service "
                                   "(scripts/reference_study.sh)")
    try:
        token = ServiceAccountToken(s.vertex_key_file, timeout=60)
        gemini = GeminiVertex(token, project=s.google_cloud_project or "", location=s.google_cloud_location,
                              timeout=s.provider_timeout_seconds, usd_per_mtok_in=s.gemini_usd_per_mtok_in,
                              usd_per_mtok_out=s.gemini_usd_per_mtok_out)
        with connect(s.database_url) as conn:
            outcomes = _ref_call(lambda: study(conn, gemini, model=s.reference_model, playbook=s.playbook_path,
                                               only=list(only) or None, max_cost=s.reference_max_cost_usd))
    except ProviderError as exc:
        raise click.ClickException(str(exc)) from None
    total = 0.0
    for o in outcomes:
        total += o.cost
        click.echo(f"{o.source_id}: " + (f"FAILED - {o.error}" if o.error else f"{o.moments} moments proposed")
                   + f"  (~${o.cost:.4f})")
    click.echo(f"estimated cost: ~${total:.4f}. Review with: comic-spy references list --status proposed")


@references.command("list")
@click.option("--status", type=click.Choice(["proposed", "approved", "rejected"]))
@click.option("--source", help="e.g. CS-REF-01")
@click.option("--guides", is_flag=True, help="Show each Short's style guide instead of moments")
def references_list(status: str | None, source: str | None, guides: bool) -> None:
    """List reference moments (or style guides)."""
    from app.control.references import latest_guides, list_moments
    from app.db import connect

    with connect(get_settings().database_url) as conn:
        if guides:
            for g in latest_guides(conn):
                if source and g["source_id"] != source:
                    continue
                sg = g["guide"].get("style_guide", {})
                click.echo(f"\n{g['source_id']} · {g['guide'].get('video_title', '')} · {g['url']}")
                for k in ("hook_pattern", "narration_pace", "sentence_style", "caption_style", "sound",
                          "ending_pattern"):
                    if sg.get(k):
                        click.echo(f"  {k.replace('_', ' ')}: {sg[k]}")
                for k in ("borrow", "avoid"):
                    for item in sg.get(k) or []:
                        click.echo(f"  {k}: {item}")
            return
        rows = list_moments(conn, status, source)
    if not rows:
        click.echo("no moments" + (f" with status {status}" if status else ""))
    for m in rows:
        click.echo(f"\n[{m['ref_id']}] {m['status'].upper()} · {m['start']}–{m['end']} · {', '.join(m['formats'])}"
                   f" · {m['evidence_type']}\n  technique: {m['technique']}\n  setup: {m['setup']}\n"
                   f"  reveal: {m['reveal']}\n  cue: {m['cue']} · hold: {m['hold']}\n  helps when: {m['when']}\n"
                   f"  watch: {m['url']}" + (f"\n  decided by {m['decided_by']}" if m["decided_by"] else "")
                   + (f": {m['note']}" if m["note"] else ""))


@references.command("approve")
@click.argument("ref_ids", nargs=-1)
@click.option("--all-proposed", "all_proposed", is_flag=True, help="Approve every proposed moment (of --source)")
@click.option("--source")
def references_approve(ref_ids: tuple[str, ...], all_proposed: bool, source: str | None) -> None:
    """Editor: approve moments so Agent 2 can use them."""
    from app.control.references import decide, proposed_ids
    from app.db import connect

    with connect(get_settings().database_url) as conn:
        ids = list(ref_ids) or (proposed_ids(conn, source) if all_proposed else [])
        if not ids:
            raise click.UsageError("name moments to approve, or use --all-proposed")
        done = _ref_call(lambda: decide(conn, ids, "approved"))
    click.echo(f"approved {len(done)}: {', '.join(done)}")


@references.command("reject")
@click.argument("ref_ids", nargs=-1, required=True)
@click.option("--note", required=True, help="Why it doesn't hold up")
def references_reject(ref_ids: tuple[str, ...], note: str) -> None:
    """Editor: reject moments (with a reason)."""
    from app.control.references import decide
    from app.db import connect

    with connect(get_settings().database_url) as conn:
        done = _ref_call(lambda: decide(conn, list(ref_ids), "rejected", note))
    click.echo(f"rejected {len(done)}: {', '.join(done)}")


# --- Ranking Shorts (app/control/ranking.py) -------------------------------------------------------------

@main.group()
def ranking() -> None:
    """Ranking Shorts: a leaderboard that fills as short stop-motion entries play."""


@ranking.command("voice")
@click.argument("spec_file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
def ranking_voice(spec_file: Path) -> None:
    """Kristen reads the intro and every entry line; writes build/ranking/<CODE>/voice/*.wav and plan.json."""
    from app.adapters.http import ProviderError
    from app.adapters.vertex import SpeechPrices
    from app.adapters.storage import store_from_settings
    from app.control.ranking import OUT_ROOT, RankingError, load_spec, voice_lines, write_plan
    from app.db import connect

    s, _, gemini = _pose_clients()
    spec = load_spec(spec_file)
    prices = SpeechPrices(s.tts_usd_per_mtok_in, s.tts_usd_per_mtok_out)
    try:
        with connect(s.database_url, autocommit=True) as conn:
            seconds = voice_lines(conn, gemini, spec, OUT_ROOT / spec["code"] / "voice", prices=prices,
                                  spend_limit=s.voice_spend_limit_usd, store=store_from_settings(s),
                                  env=s.app_env.value)
    except (ProviderError, RankingError) as exc:
        raise click.ClickException(str(exc)) from None
    for k, v in seconds.items():
        click.echo(f"{k}: {v:.2f}s")
    click.echo(f"plan: {write_plan(spec_file, seconds)}")


# --- final-cut QC (app/control/qc.py) ------------------------------------------------------------------

@main.command("qc")
@click.argument("video", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--script", "script_file", type=click.Path(exists=True, dir_okay=False, path_type=Path),
              help="The narration text, to check every word is still heard over music and sound effects")
@click.option("--episode", help="Take the narration from this episode's storyboard instead (e.g. CS-003)")
@click.option("--fix-loudness", is_flag=True, help="Write a copy normalised to -14 LUFS when loudness is off")
def qc_cmd(video: Path, script_file: Path | None, episode: str | None, fix_loudness: bool) -> None:
    """Check a finished Short before posting: length and format, loudness, brightness, caption band, narration.
    Writes <name>_qc.json and <name>_captions.png next to the video."""
    from app.control.qc import run

    s = get_settings()
    script = script_file.read_text(encoding="utf-8") if script_file else None
    if episode and not script:
        from app.db import connect
        with connect(s.database_url) as conn:
            row = conn.execute(
                """SELECT r.content->'editorial'->>'narration' FROM document_revisions r
                   JOIN documents d ON d.id = r.document_id JOIN episodes e ON e.id = d.episode_id
                   WHERE e.episode_code = %s AND d.kind = 'storyboard' ORDER BY r.id DESC LIMIT 1""",
                (episode,)).fetchone()
        script = row[0] if row else None
    gemini = None
    if script and s.vertex_key_file:
        _, _, gemini = _pose_clients()
    rep, target = run(video, script=script, gemini=gemini, model=s.reference_model, fix_loudness=fix_loudness)
    for c in rep.checks:
        mark = "ok  " if c.ok else ("note" if c.warn_only else "FAIL")
        click.echo(f"{mark} {c.name}: {c.detail}")
    if script and gemini is None:
        click.echo("note narration: not checked (no Vertex key here; run scripts/qc.sh on the Mac)")
    click.echo(f"{'PASSED' if rep.passed else 'FAILED'}: {target}  (~${rep.cost_usd:.3f})")
    if not rep.passed:
        sys.exit(1)


# --- stop-motion pose sequences (docs/STOP_MOTION.md) ------------------------------------------------

@main.group()
def poses() -> None:
    """Draw an action beat as a few key poses in the house style (stop-motion)."""


def _pose_clients():
    from app.adapters.vertex import GeminiVertex, ImagePrices, ServiceAccountToken

    s = get_settings()
    if not s.vertex_key_file:
        raise click.ClickException("VERTEX_KEY_FILE is not set; run this in the render service (scripts/poses.sh)")
    prices = ImagePrices(s.image_usd_per_mtok_in, s.image_usd_per_mtok_out_text, s.image_usd_per_mtok_out_image)
    token = ServiceAccountToken(s.vertex_key_file, timeout=60)
    gemini = GeminiVertex(token, project=s.google_cloud_project or "", location=s.google_cloud_location,
                          timeout=s.provider_timeout_seconds, usd_per_mtok_in=s.gemini_usd_per_mtok_in,
                          usd_per_mtok_out=s.gemini_usd_per_mtok_out)
    return s, prices, gemini


@poses.command("plan")
@click.argument("sequence_file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
def poses_plan(sequence_file: Path) -> None:
    """Print each frame's id and time, one per line ("k0 0.0"): scripts/blocking.sh renders a 3D still for each."""
    from app.control.poses import PoseError, load_sequence

    try:
        seq = load_sequence(sequence_file)
    except PoseError as exc:
        raise click.ClickException(str(exc)) from exc
    for fr in seq["plan"]:
        click.echo(f"{fr['id']} {fr['at']}")


@poses.command("check")
@click.argument("sequence_file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--fix/--no-fix", default=True, help="Redraw flagged frames (default) or only report them")
@click.option("--tries", default=2, show_default=True, type=click.IntRange(0, 3))
def poses_check(sequence_file: Path, fix: bool, tries: int) -> None:
    """Compare every pose with its neighbours; redraw the ones that jump (up to --tries times), report the rest.
    Writes check.json next to the frames."""
    from app.adapters.http import ProviderError
    from app.adapters.storage import store_from_settings
    from app.control.poses import PoseError, check
    from app.db import connect

    s, prices, gemini = _pose_clients()
    try:
        with connect(s.database_url, autocommit=True) as conn:
            scores, rounds, report = check(conn, store_from_settings(s), gemini, seq_path=sequence_file,
                                           model=s.image_model, size=s.image_size, prices=prices,
                                           spend_limit=s.image_spend_limit_usd, fix=fix, tries=tries)
    except (ProviderError, PoseError) as exc:
        raise click.ClickException(str(exc)) from None
    for r in rounds:
        click.echo(f"try {r['try']}: redrew {', '.join(r['redrawn'])} (~${r['cost']:.2f}); "
                   f"still flagged: {', '.join(r['still_flagged']) or 'none'}")
    flagged = [x for x in scores if x.flagged]
    for x in flagged:
        click.echo(f"FLAGGED {x.id} ({x.at:.2f}s): {'; '.join(x.reasons)}")
    click.echo(f"{len(scores)} frames checked, {len(flagged)} flagged for review. Report: {report}")


@poses.command("generate")
@click.argument("sequence_file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--redo", multiple=True, help="Redraw a frame (k3, t2_1; k3! = that frame only)")
@click.option("--base", type=click.Path(exists=True, dir_okay=False, path_type=Path),
              help="Start from this picture instead of the approved panel")
def poses_generate(sequence_file: Path, redo: tuple[str, ...], base: Path | None) -> None:
    """Gemini draws the sequence's missing poses in order (runs in the render service, which holds the Vertex
    key). Output: build/poses/<CODE>/<PANEL>_<sequence>/NN.png and manifest.json."""
    from app.adapters.http import ProviderError
    from app.adapters.storage import store_from_settings
    from app.control.images import total_spend
    from app.control.poses import PoseError, generate
    from app.db import connect

    s, prices, gemini = _pose_clients()
    try:
        with connect(s.database_url, autocommit=True) as conn:
            outcomes, out = generate(conn, store_from_settings(s), gemini, seq_path=sequence_file,
                                     model=s.image_model, size=s.image_size, prices=prices,
                                     spend_limit=s.image_spend_limit_usd, redo=list(redo), base=base)
            spent = total_spend(conn)
    except (ProviderError, PoseError) as exc:
        raise click.ClickException(str(exc)) from None
    for o in outcomes:
        if o.skipped:
            click.echo(f"frame {o.index:02d}: {o.skipped}")
        elif o.error:
            click.echo(f"frame {o.index:02d}: FAILED - {o.error}  (~${o.cost:.4f})")
        else:
            click.echo(f"frame {o.index:02d}: drawn  (~${o.cost:.4f})")
    click.echo(f"frames: {out}")
    click.echo(f"this run ~${sum(o.cost for o in outcomes):.4f}; all image requests so far ~${spent:.2f} "
               f"of IMAGE_SPEND_LIMIT_USD=${s.image_spend_limit_usd:.0f}")
    if any(o.error for o in outcomes):
        sys.exit(1)


# --- panel illustrations (Agent 3, Gemini image on Vertex AI) ----------------------------------------

@main.group()
def images() -> None:
    """Draw the storyboard panels as original illustrations and review them."""


def _img_call(fn):
    from app.control.images import ImageError

    try:
        return fn()
    except ImageError as exc:
        raise click.ClickException(str(exc)) from None


PANEL_CHOICE = click.Choice(["P1", "P2", "P3", "P4", "P5"])


@images.command("generate")
@click.argument("episode_code")
@click.option("--panel", "panels", multiple=True, type=PANEL_CHOICE,
              help="Redraw only these panels (even if they have an image waiting for review)")
@click.option("--direction", help="Replace this panel's art direction for the drawing (one --panel only), "
                                 "e.g. to describe the scene without character names")
@click.option("--as", "actor")
def images_generate(episode_code: str, panels: tuple[str, ...], direction: str | None, actor: str | None) -> None:
    """Gemini draws each panel of the current storyboard (runs in the render service, which holds the
    Vertex key). Panels with an image waiting for review or approved are skipped unless named."""
    from app.adapters.http import ProviderError
    from app.adapters.storage import store_from_settings
    from app.adapters.vertex import GeminiVertex, ImagePrices, ServiceAccountToken
    from app.control.images import generate, total_spend
    from app.db import connect

    s = get_settings()
    if not s.vertex_key_file:
        raise click.ClickException("VERTEX_KEY_FILE is not set; run this in the render service "
                                   "(scripts/panel_images.sh)")
    prices = ImagePrices(s.image_usd_per_mtok_in, s.image_usd_per_mtok_out_text, s.image_usd_per_mtok_out_image)
    try:
        token = ServiceAccountToken(s.vertex_key_file, timeout=60)
        gemini = GeminiVertex(token, project=s.google_cloud_project or "", location=s.google_cloud_location,
                              timeout=s.provider_timeout_seconds, usd_per_mtok_in=s.gemini_usd_per_mtok_in,
                              usd_per_mtok_out=s.gemini_usd_per_mtok_out)
        with connect(s.database_url, autocommit=True) as conn:
            outcomes = _img_call(lambda: generate(
                conn, store_from_settings(s), gemini, env=s.app_env.value, episode_code=episode_code,
                panels=list(panels) or None, model=s.image_model, size=s.image_size, prices=prices,
                spend_limit=s.image_spend_limit_usd, max_attempts=s.max_image_attempts_per_panel,
                actor=_identity(actor), direction=direction))
            spent = total_spend(conn)
    except ProviderError as exc:
        raise click.ClickException(str(exc)) from None
    for o in outcomes:
        if o.skipped:
            click.echo(f"{o.panel_id}: skipped - {o.skipped}")
        elif o.error:
            click.echo(f"{o.panel_id}: attempt {o.attempt} FAILED - {o.error}  (~${o.cost:.4f})")
        else:
            click.echo(f"{o.panel_id}: attempt {o.attempt} drawn  (~${o.cost:.4f})")
    click.echo(f"this run ~${sum(o.cost for o in outcomes):.4f}; all image requests so far ~${spent:.2f} "
               f"of IMAGE_SPEND_LIMIT_USD=${s.image_spend_limit_usd:.0f}")


@images.command("list")
@click.argument("episode_code")
def images_list(episode_code: str) -> None:
    """Every image request for the current storyboard revision, with decisions and cost."""
    from app.control.images import list_images, total_spend
    from app.db import connect

    with connect(get_settings().database_url) as conn:
        revision, rows = _img_call(lambda: list_images(conn, episode_code))
        spent = total_spend(conn)
    click.echo(f"{episode_code} · storyboard revision {revision} · image spend so far ~${spent:.2f}")
    for r in rows:
        state = r["status"] if r["outcome"] == "generated" else "failed"
        extra = r["note"] or r["error"] or ""
        click.echo(f"  {r['panel']} attempt {r['attempt']}: {state:<8} ~${float(r['cost']):.4f}"
                   + (f"  {extra[:160]}" if extra else ""))
    from app.contracts.handoffs import Storyboard
    from app.control.images import approved_images

    with connect(get_settings().database_url) as conn:
        rev_id, content = conn.execute("""SELECT r.id, r.content FROM episodes e JOIN document_revisions r
                                          ON r.id = e.current_storyboard_revision_id WHERE e.episode_code = %s""",
                                       (episode_code,)).fetchone()
        carried = {p: a for p, a in approved_images(conn, rev_id, Storyboard.model_validate(content)).items()
                   if a["carried"]}
    for pid, a in sorted(carried.items()):
        click.echo(f"  {pid} approved on revision {a['revision']} (attempt {a['attempt']}), carried over: same art direction")
    if not rows and not carried:
        click.echo("  no images yet (scripts/panel_images.sh)")


@images.command("sheet")
@click.argument("episode_code")
@click.option("--out", type=click.Path(path_type=Path), default=None,
              help="Default: build/images/<EPISODE_CODE>")
def images_sheet(episode_code: str, out: Path | None) -> None:
    """Copy the current images into a folder with an index.html you can open."""
    from app.adapters.storage import store_from_settings
    from app.control.images import write_sheet
    from app.db import connect

    s = get_settings()
    out = out or REPO_ROOT / "build" / "images" / episode_code
    with connect(s.database_url) as conn:
        index = _img_call(lambda: write_sheet(conn, store_from_settings(s), episode_code, out))
    rel = index.relative_to(REPO_ROOT) if index.is_relative_to(REPO_ROOT) else index
    click.echo(f"open it on your Mac with: open {rel}")


def _decide_many(episode_code: str, panel_ids: tuple[str, ...], all_panels: bool, attempt: int | None,
                 decision: str, note: str | None) -> None:
    from app.control.images import ImageError, decide
    from app.db import connect

    if all_panels:
        panel_ids = ("P1", "P2", "P3", "P4", "P5")
    if not panel_ids:
        raise click.UsageError("name the panels (e.g. P1 P3) or use --all")
    if attempt is not None and len(panel_ids) > 1:
        raise click.UsageError("--attempt works with one panel")
    with connect(get_settings().database_url) as conn:
        for pid in panel_ids:
            try:
                with conn.transaction():
                    n = decide(conn, episode_code, pid, attempt, decision, note)
                click.echo(f"{episode_code} {pid} attempt {n} {decision}")
            except ImageError as exc:
                click.echo(f"{episode_code} {pid}: {exc}")


@images.command("approve")
@click.argument("episode_code")
@click.argument("panel_ids", nargs=-1, type=PANEL_CHOICE)
@click.option("--attempt", type=int, help="An older image (default: each panel's newest)")
def images_approve(episode_code: str, panel_ids: tuple[str, ...], attempt: int | None) -> None:
    """Editor: approve panels' newest images (each becomes cleared for production)."""
    _decide_many(episode_code, panel_ids, False, attempt, "approved", None)


@images.command("reject")
@click.argument("episode_code")
@click.argument("panel_ids", nargs=-1, type=PANEL_CHOICE)
@click.option("--all", "all_panels", is_flag=True, help="Every panel")
@click.option("--attempt", type=int, help="An older image (default: each panel's newest)")
@click.option("--note", required=True, help="What to fix; the next drawing of these panels is told")
def images_reject(episode_code: str, panel_ids: tuple[str, ...], all_panels: bool, attempt: int | None,
                  note: str) -> None:
    """Editor: reject panels' newest images with a note; scripts/panel_images.sh redraws them."""
    _decide_many(episode_code, panel_ids, all_panels, attempt, "rejected", note)
    click.echo("redraw with: scripts/panel_images.sh " + episode_code)


# --- YouTube (Milestone 4) ------------------------------------------------------------------------

@main.group()
def youtube() -> None:
    """Connect the channel for private uploads."""


@youtube.command("connect")
@click.option("--client", "client_file", type=click.Path(path_type=Path), required=True,
              help="The OAuth client JSON (Desktop app) downloaded from Google Cloud")
@click.option("--out", "out_file", type=click.Path(path_type=Path), required=True,
              help="Where to write the publisher's credentials (outside the repo)")
@click.option("--port", default=8765, show_default=True)
def youtube_connect(client_file: Path, out_file: Path, port: int) -> None:
    """Sign in to Google once and save upload access for the publisher (scripts/youtube_connect.sh)."""
    from app.adapters.http import ProviderError
    from app.control.youtube_auth import AuthError, connect

    def show(url: str) -> None:
        click.echo("\nOpen this link in your browser, sign in with the Google account that owns the channel, and "
                   "allow access:\n")
        click.echo(url)
        click.echo("\n(Google may warn that the app isn't verified: choose Advanced, then Go to Comic Spy.)\n"
                   "Waiting for you to finish in the browser...")

    try:
        channel = connect(client_file, out_file, port=port, show=show)
    except (AuthError, ProviderError) as exc:
        raise click.ClickException(str(exc)) from None
    click.echo(f"\nConnected to the channel \"{channel['title']}\".")
    click.echo(f"YOUTUBE_CHANNEL_ID={channel['id']}")


@main.group()
def release() -> None:
    """Releases: what was uploaded where."""


@release.command("show")
@click.argument("episode_code")
def release_show(episode_code: str) -> None:
    """The episode's release: status, YouTube video and where to check it."""
    from app.db import connect

    with connect(get_settings().database_url) as conn:
        row = conn.execute("""SELECT rl.status, rl.youtube_video_id, rl.channel_id, rl.metadata_snapshot->>'title'
                              FROM releases rl JOIN episodes e ON e.id = rl.episode_id
                              WHERE e.episode_code = %s ORDER BY rl.id DESC LIMIT 1""", (episode_code,)).fetchone()
    if row is None:
        raise click.ClickException(f"{episode_code} has no release yet")
    status, video, channel, title = row
    click.echo(f"{episode_code}: {status}  ·  \"{title}\"  ·  channel {channel}")
    if video:
        click.echo(f"private video {video}: check it in YouTube Studio: https://studio.youtube.com/video/{video}/edit")


@youtube.command("check")
def youtube_check() -> None:
    """Publisher only: confirm the saved access still works and which channel it uploads to."""
    from app.adapters.http import ProviderError
    from app.adapters.youtube import Credentials, YouTube
    from app.workers.base import Blocked
    from app.workers.publish import load_publisher_credentials

    try:
        creds = Credentials.load(load_publisher_credentials())
        channel = YouTube(creds).my_channel()
    except (Blocked, ProviderError, ValueError) as exc:
        raise click.ClickException(str(exc)) from None
    want = get_settings().youtube_channel_id
    click.echo(f"YouTube access OK: channel \"{channel['title']}\" ({channel['id']})")
    if want and want != channel["id"]:
        raise click.ClickException(f"YOUTUBE_CHANNEL_ID in .env is {want}, but the saved access is for {channel['id']}")


# --- Kristen's voice (Gemini-TTS on Vertex AI) --------------------------------------------------------

@main.group()
def voice() -> None:
    """Pick Kristen's voice from Gemini-TTS samples."""


def _voice_call(fn):
    from app.control.voice import VoiceError

    try:
        return fn()
    except VoiceError as exc:
        raise click.ClickException(str(exc)) from None


@voice.command("samples")
@click.option("--episode", help="Read this episode's narration (shows real pacing); default: a short intro")
@click.option("--voice", "voices", multiple=True, help="Gemini voice names (default: six to start from)")
@click.option("--text", "text_opt", help="Read this text instead (e.g. a Short's real lines)")
@click.option("--as", "actor")
def voice_samples(episode: str | None, voices: tuple[str, ...], text_opt: str | None, actor: str | None) -> None:
    """Gemini voices read the same script in Kristen's style (runs in the render service)."""
    from app.adapters.http import ProviderError
    from app.adapters.storage import store_from_settings
    from app.adapters.vertex import GeminiVertex, ServiceAccountToken, SpeechPrices
    from app.control.voice import DEFAULT_TEXT, DEFAULT_VOICES, KRISTEN_STYLE, episode_narration, samples, total_spend
    from app.db import connect

    s = get_settings()
    if not s.vertex_key_file:
        raise click.ClickException("VERTEX_KEY_FILE is not set; run this in the render service "
                                   "(scripts/voice_samples.sh)")
    prices = SpeechPrices(s.tts_usd_per_mtok_in, s.tts_usd_per_mtok_out)
    try:
        gemini = GeminiVertex(ServiceAccountToken(s.vertex_key_file, timeout=60), project=s.google_cloud_project or "",
                              location=s.google_cloud_location, timeout=s.provider_timeout_seconds,
                              usd_per_mtok_in=s.gemini_usd_per_mtok_in, usd_per_mtok_out=s.gemini_usd_per_mtok_out)
        with connect(s.database_url, autocommit=True) as conn:
            text = text_opt or (_voice_call(lambda: episode_narration(conn, episode)) if episode else DEFAULT_TEXT)
            outcomes = _voice_call(lambda: samples(
                conn, store_from_settings(s), gemini, env=s.app_env.value, voices=list(voices or DEFAULT_VOICES),
                text=text, style=KRISTEN_STYLE, model=s.tts_model, prices=prices,
                spend_limit=s.voice_spend_limit_usd, actor=_identity(actor)))
            spent = total_spend(conn)
    except ProviderError as exc:
        raise click.ClickException(str(exc)) from None
    for o in outcomes:
        if o.skipped:
            click.echo(f"{o.voice}: skipped - {o.skipped}")
        elif o.error:
            click.echo(f"{o.voice}: FAILED - {o.error}  (~${o.cost:.4f})")
        else:
            click.echo(f"{o.voice}: {o.seconds:.1f}s  (~${o.cost:.4f})")
    click.echo(f"this run ~${sum(o.cost for o in outcomes):.4f}; all speech so far ~${spent:.2f} of "
               f"VOICE_SPEND_LIMIT_USD=${s.voice_spend_limit_usd:.0f}")


@voice.command("list")
def voice_list() -> None:
    """Samples, decisions, spend and Kristen's current voice."""
    from app.control.voice import current_voice, list_samples, total_spend
    from app.db import connect

    with connect(get_settings().database_url) as conn:
        rows, chosen, spent = list_samples(conn), current_voice(conn), total_spend(conn)
    click.echo("Kristen's voice: " + (f"{chosen['voice']} (sample {chosen['sample_request_id']}, {chosen['model']}, "
                                      f"approved by {chosen['decided_by']})" if chosen else "not chosen yet"))
    click.echo(f"speech spend so far ~${spent:.2f}")
    for r in rows:
        state = r["decision"] or ("failed" if r["outcome"] != "generated" else "waiting")
        secs = f"{float(r['seconds']):.1f}s" if r["seconds"] else "-"
        extra = r["note"] or r["error"] or ""
        click.echo(f"  #{r['id']} {r['voice']:<12} {state:<9} {secs:>6} ~${float(r['cost']):.4f}"
                   + (f"  {extra[:150]}" if extra else ""))


@voice.command("sheet")
@click.option("--out", type=click.Path(path_type=Path), default=None, help="Default: build/voices")
def voice_sheet(out: Path | None) -> None:
    """Copy the samples into a folder with an index.html that plays them."""
    from app.adapters.storage import store_from_settings
    from app.control.voice import write_sheet
    from app.db import connect

    s = get_settings()
    out = out or REPO_ROOT / "build" / "voices"
    with connect(s.database_url) as conn:
        index = write_sheet(conn, store_from_settings(s), out)
    rel = index.relative_to(REPO_ROOT) if index.is_relative_to(REPO_ROOT) else index
    click.echo(f"open it on your Mac with: open {rel}")


@voice.command("approve")
@click.argument("voice_name")
@click.option("--sample", "sample_id", type=int, help="A specific sample id (default: that voice's newest)")
def voice_approve(voice_name: str, sample_id: int | None) -> None:
    """Editor: make this voice Kristen's voice for every narration."""
    from app.control.voice import decide
    from app.db import connect

    with connect(get_settings().database_url) as conn:
        rid = _voice_call(lambda: decide(conn, voice_name.capitalize(), "approved", None, sample_id))
    click.echo(f"Kristen's voice is now {voice_name.capitalize()} (sample {rid})")


@voice.command("reject")
@click.argument("voice_name")
@click.option("--note", required=True)
@click.option("--sample", "sample_id", type=int)
def voice_reject(voice_name: str, note: str, sample_id: int | None) -> None:
    """Editor: reject a voice's sample with a note."""
    from app.control.voice import decide
    from app.db import connect

    with connect(get_settings().database_url) as conn:
        rid = _voice_call(lambda: decide(conn, voice_name.capitalize(), "rejected", note, sample_id))
    click.echo(f"{voice_name.capitalize()} sample {rid} rejected")


@main.group()
def trace() -> None:
    """Section 1.3: follow one episode end to end."""


@trace.command("start")
@click.argument("episode_code")
def trace_start(episode_code: str) -> None:
    from app.control.trace import start
    from app.db import connect

    with connect(get_settings().database_url) as conn:
        click.echo(f"queued research job {start(conn, episode_code)} for {episode_code}")


@trace.command("show")
@click.argument("episode_code")
@click.option("--json", "as_json", is_flag=True)
def trace_show(episode_code: str, as_json: bool) -> None:
    """Verify the episode across the database, attempt logs, stored media and the vault."""
    from app.adapters.storage import store_from_settings
    from app.control.trace import render_text, trace_report
    from app.db import connect

    settings = get_settings()
    with connect(settings.database_url) as conn:
        rep = trace_report(conn, store_from_settings(settings), settings.vault_path, episode_code)
    click.echo(json.dumps(rep.as_dict(), indent=2, default=str) if as_json else render_text(rep))
    if not rep.ok:
        sys.exit(1)


# --- Production Station ------------------------------------------------------------------------------------

@main.group()
def station() -> None:
    """The Production Station web app (scripts/station.sh starts it at http://localhost:8800)."""


@station.command("run")
@click.option("--host", default="127.0.0.1", show_default=True,
              help="Address to listen on (0.0.0.0 inside Docker, which publishes it on 127.0.0.1 only)")
@click.option("--port", default=8800, show_default=True)
def station_run(host: str, port: int) -> None:
    """Serve the station. Connect with your own editor login (DATABASE_URL) so approvals record you."""
    import logging

    from app.station.server import serve

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    click.echo(f"Production Station: http://localhost:{port}")
    serve(get_settings(), host, port)


# --- operations --------------------------------------------------------------

@main.command("health")
def health() -> None:
    """Readiness: database, schema, scheduler state, queue and storage."""
    from app.adapters.storage import store_from_settings
    from app.control.scheduler import readiness
    from app.db import connect

    settings = get_settings()
    with connect(settings.database_url) as conn:
        report = readiness(conn)
    try:
        store_from_settings(settings).readiness()
        report["storage"] = "ready"
    except Exception as exc:  # report, don't crash, so the operator sees every check
        report["storage"] = f"error: {type(exc).__name__}"
    _echo_json(report)


@main.group()
def scheduling() -> None:
    """Scheduling controls (start disabled; pause stops new scheduling)."""


@scheduling.command("pause")
@click.option("--as", "actor")
def scheduling_pause(actor: str | None) -> None:
    from app.control.scheduler import set_paused
    from app.db import connect

    with connect(get_settings().database_url) as conn:
        set_paused(conn, True, _identity(actor))
    click.echo("scheduling paused")


@scheduling.command("auto-assign")
@click.argument("state", type=click.Choice(["on", "off"]))
@click.option("--max-in-progress", default=3, show_default=True)
@click.option("--as", "actor")
def scheduling_auto_assign(state: str, max_in_progress: int, actor: str | None) -> None:
    """Let the scheduler process queue eligible topics on its own (off by default)."""
    from app.control.scheduler import set_auto_assign
    from app.db import connect

    with connect(get_settings().database_url) as conn:
        set_auto_assign(conn, state == "on", max_in_progress, _identity(actor))
    click.echo(f"auto-assign {state} (max {max_in_progress} episodes in progress)")


@scheduling.command("resume")
@click.option("--as", "actor")
def scheduling_resume(actor: str | None) -> None:
    from app.control.scheduler import set_paused
    from app.db import connect

    with connect(get_settings().database_url) as conn:
        set_paused(conn, False, _identity(actor))
    click.echo("scheduling resumed")


# --- knowledge, lessons and work summaries (migration 0017) --------------------------------

@main.group()
def knowledge() -> None:
    """What agents are briefed with at the start of every job."""


@knowledge.command("sync")
@click.option("--no-embed", is_flag=True, help="Index for keyword search only (no Vertex calls)")
def knowledge_sync(no_embed: bool) -> None:
    """Re-index the playbook, plan docs, approved lessons, episode notes, editor notes and work summaries.

    Meaning search needs the Vertex key, so run it in the render service (scripts/knowledge_sync.sh)."""
    from app.adapters.http import ProviderError
    from app.config import Providers
    from app.control.lessons import write_vault
    from app.db import connect
    from app.knowledge.embed import vertex_embedder
    from app.knowledge.store import sync

    s = get_settings()
    embedder = None
    if not no_embed:
        if s.providers is not Providers.live and not s.vertex_key_file:
            click.echo("fixture providers and no Vertex key: keyword index only")
        else:
            try:
                embedder = vertex_embedder(s)
            except ProviderError as exc:
                raise click.ClickException(f"{exc} (or use --no-embed)") from None
    try:
        with connect(s.database_url, autocommit=True) as conn:
            rep = sync(conn, s, embedder, progress=click.echo)
            lessons = write_vault(conn, s.vault_path)
    except ProviderError as exc:
        raise click.ClickException(f"{exc}; passages already embedded are kept, run sync again to resume") from None
    kinds = ", ".join(f"{k} {n}" for k, n in sorted(rep.by_kind.items()))
    click.echo(f"indexed: {kinds}; vault/lessons has {lessons} lesson files")


@knowledge.command("ask")
@click.argument("text")
@click.option("--stage", default="script", show_default=True, help="research, script, editorial_final, ...")
@click.option("--episode", help="Use this episode's stored search vector (meaning search) and exclude its own notes")
def knowledge_ask(text: str, stage: str, episode: str | None) -> None:
    """See what an agent would be told: the rules and past work a search returns."""
    from app.db import connect
    from app.knowledge.store import search

    s = get_settings()
    with connect(s.database_url) as conn:
        vec = model = ep_id = None
        if episode:
            row = conn.execute("""SELECT e.id, q.embedding::text, q.embed_model FROM episodes e
                                  LEFT JOIN knowledge_queries q ON q.episode_id = e.id AND q.stage = %s
                                  WHERE e.episode_code = %s""", (stage, episode)).fetchone()
            if not row:
                raise click.ClickException(f"episode {episode} not found")
            ep_id, vec, model = row
        hits, mode = search(conn, stage, text, query_vec=vec, embed_model=model, rules=s.briefing_rules,
                            context=s.briefing_context, exclude_episode=ep_id)
    click.echo(f"search: {mode}" + ("" if vec else " (no stored search vector: keyword only)"))
    for h in hits:
        tag = ("LESSON" if h.kind == "lesson" else "RULE") if h.is_rule else "context"
        click.echo(f"\n[{h.ref}] {tag} · {h.heading}  (score {h.score})")
        click.echo("  " + h.body[:400].replace("\n", "\n  "))
    if not hits:
        click.echo("nothing found; run `cs knowledge sync` first")


@knowledge.command("status")
def knowledge_status() -> None:
    """Passages indexed by kind, how many have meaning vectors, and lessons by status."""
    from app.db import connect
    from app.knowledge.store import stats

    with connect(get_settings().database_url) as conn:
        rows = stats(conn)
        lessons = conn.execute("SELECT status, count(*) FROM current_lessons GROUP BY status ORDER BY status").fetchall()
        queries = conn.execute("SELECT count(*) FROM knowledge_queries").fetchone()[0]
    for kind, n, embedded, rule in rows:
        click.echo(f"{kind:13} {n:4} passages  {embedded:4} with meaning vectors  {'rules' if rule else 'context'}")
    click.echo(f"episode search vectors: {queries}")
    click.echo("lessons: " + (", ".join(f"{st} {n}" for st, n in lessons) or "none yet"))


@main.group()
def lessons() -> None:
    """Lessons agents propose; only the ones you approve are used in briefings."""


def _lesson_call(fn):
    from app.control.lessons import LessonError

    try:
        return fn()
    except LessonError as exc:
        raise click.ClickException(str(exc)) from None


def _show_lesson(r: dict) -> None:
    where = f"{r['episode_code'] or '-'}" + (f" · {r['from_stage']}" if r["from_stage"] else "")
    click.echo(f"{r['ref']}  {r['status'].upper():8}  [{', '.join(r['stages'] or ['all stages'])}]  from {where}")
    click.echo(f"  {r['text']}")
    if r["evidence"]:
        click.echo(f"  evidence: {r['evidence'][:300]}")
    if r["note"]:
        click.echo(f"  editor note: {r['note']}")


@lessons.command("list")
@click.option("--status", type=click.Choice(["draft", "approved", "rejected", "retired"]),
              help="Default: drafts waiting for you, then approved")
def lessons_list(status: str | None) -> None:
    from app.control.lessons import list_lessons
    from app.db import connect

    with connect(get_settings().database_url) as conn:
        rows = list_lessons(conn, status) if status else \
            list_lessons(conn, "draft") + list_lessons(conn, "approved")
    if not rows:
        click.echo("no lessons" + (f" with status {status}" if status else " yet"))
    for r in rows:
        _show_lesson(r)


@lessons.command("add")
@click.argument("text")
@click.option("--stage", "stages", multiple=True, help="Stages it applies to (default: all)")
@click.option("--episode", help="Episode it came from")
@click.option("--evidence")
def lessons_add(text: str, stages: tuple[str, ...], episode: str | None, evidence: str | None) -> None:
    """Write a lesson yourself (it starts as a draft; approve it to use it)."""
    from app.control.lessons import add
    from app.db import connect

    with connect(get_settings().database_url, autocommit=True) as conn:
        ref = _lesson_call(lambda: add(conn, text, stages, evidence, episode))
    click.echo(f"{ref} added as a draft; `cs lessons approve {ref}` to use it")


def _decided(conn, row) -> None:
    from app.control.lessons import write_vault

    write_vault(conn, get_settings().vault_path)
    _show_lesson(row)
    click.echo("run `cs knowledge sync` (scripts/knowledge_sync.sh) so briefings pick this up")


@lessons.command("approve")
@click.argument("ref")
@click.option("--text", help="Approve with your own wording")
@click.option("--stage", "stages", multiple=True, help="Change which stages it applies to")
@click.option("--note")
def lessons_approve(ref: str, text: str | None, stages: tuple[str, ...], note: str | None) -> None:
    from app.control.lessons import decide
    from app.db import connect

    with connect(get_settings().database_url, autocommit=True) as conn:
        _decided(conn, _lesson_call(lambda: decide(conn, ref, "approved", text=text, stages=stages, note=note)))


@lessons.command("reject")
@click.argument("ref")
@click.option("--note", required=True)
def lessons_reject(ref: str, note: str) -> None:
    from app.control.lessons import decide
    from app.db import connect

    with connect(get_settings().database_url, autocommit=True) as conn:
        _decided(conn, _lesson_call(lambda: decide(conn, ref, "rejected", note=note)))


@lessons.command("retire")
@click.argument("ref")
@click.option("--note", required=True)
def lessons_retire(ref: str, note: str) -> None:
    """Stop using an approved lesson (history is kept)."""
    from app.control.lessons import decide
    from app.db import connect

    with connect(get_settings().database_url, autocommit=True) as conn:
        _decided(conn, _lesson_call(lambda: decide(conn, ref, "retired", note=note)))


@main.command("summaries")
@click.argument("episode_code")
def show_summaries(episode_code: str) -> None:
    """Every agent's work summary for a Short, in order, with its rule report."""
    from app.control.lessons import summaries
    from app.db import connect

    with connect(get_settings().database_url) as conn:
        rows = summaries(conn, episode_code)
    if not rows:
        click.echo(f"no work summaries for {episode_code} yet")
    for r in rows:
        who = "agent" if r["author"] == "agent" else "code"
        click.echo(f"\n== {r['stage']} attempt {r['attempt']} · {r['outcome']} · written by {who} · "
                   f"{r['created_at']:%Y-%m-%d %H:%M}")
        click.echo(f"What I did: {r['what_i_did']}")
        for label, key in (("Decision", "key_decisions"), ("Problem/fix", "problems_fixes"),
                           ("Open issue", "open_issues")):
            for item in r[key] or []:
                click.echo(f"  {label}: {item}")
        for rule in r["rules"] or []:
            click.echo(f"  Rule [{rule['id']}] {rule['status']}: {rule['note']}")
        if r["lesson_proposed"]:
            click.echo(f"  Lesson proposed: {r['lesson_proposed']}")


# --- animation course (docs/plan/animation_course.md) ------------------------------------

@main.group()
def course() -> None:
    """Animation course for Agents 2, 3 and 4 (Pixar in a Box)."""


def _course_call(fn):
    from app.control.course import CourseError

    try:
        return fn()
    except CourseError as exc:
        raise click.ClickException(str(exc)) from None


@course.command("watch")
@click.option("--module", "modules", multiple=True,
              type=click.Choice(["M1", "M2", "M3", "M4", "M5", "M6", "M7", "reference"]), help="Only these modules")
@click.option("--video", "videos", multiple=True, help="Only these YouTube video IDs")
@click.option("--limit", type=int, help="Watch at most this many videos this run")
@click.option("--parallel", default=4, show_default=True, help="Videos watched at the same time")
@click.option("--redo", is_flag=True, help="Watch again even if notes exist (adds a new version)")
def course_watch(modules, videos, limit, parallel, redo) -> None:
    """Gemini watches the approved course videos (Pixar in a Box, Module 7) and records study notes (runs in the render service,
    which holds the Vertex key). Stops at COURSE_SPEND_LIMIT_USD; re-run to continue where it stopped."""
    from app.adapters.http import ProviderError
    from app.adapters.vertex import GeminiVertex, ServiceAccountToken
    from app.control.course import load_catalogue, study, total_spend
    from app.db import connect

    s = get_settings()
    if not s.vertex_key_file:
        raise click.ClickException("VERTEX_KEY_FILE is not set; run this in the render service (scripts/course_watch.sh)")
    try:
        gemini = GeminiVertex(ServiceAccountToken(s.vertex_key_file, timeout=60), project=s.google_cloud_project or "",
                              location=s.google_cloud_location, timeout=s.provider_timeout_seconds,
                              usd_per_mtok_in=s.gemini_usd_per_mtok_in, usd_per_mtok_out=s.gemini_usd_per_mtok_out)
        with connect(s.database_url, autocommit=True) as conn:
            added = _course_call(lambda: load_catalogue(conn, [s.course_catalogue, s.course_catalogue_m7]))
            if added:
                click.echo(f"catalogue: {added} videos added")
            views = _course_call(lambda: study(conn, gemini, model=s.reference_model,
                                               spend_limit=s.course_spend_limit_usd, modules=list(modules) or None,
                                               video_ids=list(videos) or None, limit=limit, redo=redo,
                                               parallel=parallel, progress=click.echo))
            spent = total_spend(conn)
    except ProviderError as exc:
        raise click.ClickException(str(exc)) from None
    ok = sum(1 for v in views if v.notes)
    click.echo(f"this run: {ok} notes, {len(views) - ok} failed, ~${sum(v.cost for v in views):.2f}; "
               f"all course viewings ~${spent:.2f} of COURSE_SPEND_LIMIT_USD=${s.course_spend_limit_usd:.0f}")


@course.command("status")
def course_status() -> None:
    """Videos with notes per module, minutes and spend."""
    from app.control.course import MODULES, status, total_spend
    from app.db import connect

    s = get_settings()
    with connect(s.database_url) as conn:
        rows, spent = status(conn), total_spend(conn)
        failed = conn.execute("""SELECT v.n, v.title, c.error FROM course_videos v JOIN LATERAL (
                                     SELECT outcome, error FROM course_notes n WHERE n.video_id = v.video_id
                                     ORDER BY id DESC LIMIT 1) c ON c.outcome IN ('failed', 'unwatched')
                                 ORDER BY v.n""").fetchall()
    if not rows:
        click.echo("catalogue not loaded yet; run scripts/course_watch.sh")
    for module, total, done, minutes, cost in rows:
        click.echo(f"{module:9} {MODULES[module]:18} {done:3}/{total:<3} videos  {int(minutes):4} min  ~${float(cost):.2f}")
    click.echo(f"spent ~${spent:.2f} of COURSE_SPEND_LIMIT_USD=${s.course_spend_limit_usd:.0f}")
    for n, title, err in failed:
        click.echo(f"  needs a re-watch: #{n} {title}: {err}")


@course.command("export")
@click.option("--out", default="build/course", show_default=True)
def course_export(out: str) -> None:
    """Write the notes as one Markdown file per module (for Phase 3 cards)."""
    from app.control.course import export
    from app.db import connect

    with connect(get_settings().database_url) as conn:
        counts = export(conn, Path(out))
    for mod, n in counts.items():
        click.echo(f"{out}/{mod}.md  {n} lessons")


@course.command("practice-plan")
@click.argument("episode_code")
@click.option("--module", default="M3", show_default=True, type=click.Choice(["M3", "M7"]))
def course_practice_plan(episode_code: str, module: str) -> None:
    """Agent 2 writes a motion plan from the module's cards (worker service, Claude)."""
    from app.adapters.http import ProviderError
    from app.adapters.models import ClaudeClient
    from app.control.practice import PracticeError, make_plan
    from app.db import connect

    s = get_settings()
    try:
        claude = ClaudeClient(s.anthropic_api_key.get_secret_value() if s.anthropic_api_key else "", s.anthropic_model,
                              timeout=s.provider_timeout_seconds, usd_per_mtok_in=s.anthropic_usd_per_mtok_in,
                              usd_per_mtok_out=s.anthropic_usd_per_mtok_out)
        with connect(s.database_url, autocommit=True) as conn:
            plan = make_plan(conn, claude, episode_code=episode_code, module=module)
    except (ProviderError, PracticeError) as exc:
        raise click.ClickException(str(exc)) from None
    click.echo(f"Agent 2 · {module} shot list, attempt {plan['attempt']} (~${plan['cost']:.3f})"
               + (" · using Agent 4's feedback" if plan["feedback_from"] else ""))
    for p in plan["panels"]:
        click.echo(f"  {p['panel_id']} ({p['transition_in']} in) · {p['feel']}")
        for c in p.get("characters", []):
            click.echo(f"      {c['who']}: {c['motion']}")
        for b in p["beats"]:
            extra = (f" + {b['effect']}" if b["effect"] != "none" else "") + \
                    (f" + {b['sound_word']}" if b.get("sound_word") else "")
            click.echo(f"      on \"{b['on_words']}\": {b['camera']} {b['target']}{extra}")
    ws = plan["work_summary"]
    applied = sum(r["status"] == "applied" for r in ws["rules"])
    click.echo(f"  card report: {applied} applied, {len(ws['rules']) - applied} not relevant")


@course.command("practice-render")
@click.argument("episode_code")
@click.option("--module", default="M3", show_default=True, type=click.Choice(["M3", "M7"]))
@click.option("--out", default="build/renders", show_default=True)
@click.option("--veo", is_flag=True, help="Also animate the other panels' characters with Veo (off: CS-001 warped)")
@click.option("--as", "actor")
def course_practice_render(episode_code: str, module: str, out: str, veo: bool, actor: str | None) -> None:
    """Agent 3 renders the practice video from the newest shot list (render service): where Kristen isn't drawn
    she walks through the panel as a cut-out from her approved pose set; with --veo, Veo also animates the other
    panels' characters (VIDEO_USD_PER_SECOND per second, each clip checked). Each beat's target is found in the
    art, then the motion comic is rendered."""
    from app.adapters.http import ProviderError, post_json
    from app.adapters.storage import store_from_settings
    from app.adapters.vertex import GeminiVertex, ServiceAccountToken, animate_image
    from app.control.images import ImageError
    from app.control.practice import PracticeError, render_practice
    from app.db import connect
    from app.workers.live_render import LiveRenderError

    s = get_settings()
    gemini = animate = None
    if s.vertex_key_file:
        token = ServiceAccountToken(s.vertex_key_file, timeout=60)
        gemini = GeminiVertex(token, project=s.google_cloud_project or "", location=s.google_cloud_location,
                              timeout=s.provider_timeout_seconds, usd_per_mtok_in=s.gemini_usd_per_mtok_in,
                              usd_per_mtok_out=s.gemini_usd_per_mtok_out)

        def animate(image, mime, prompt, secs, references=None):
            return animate_image(post_json, token, project=s.google_cloud_project or "", location=s.video_location,
                                 model=s.video_model, image=image, mime=mime, prompt=prompt, seconds=secs,
                                 usd_per_second=s.video_usd_per_second, resolution=s.video_resolution,
                                 timeout=s.provider_timeout_seconds, references=references)
        if not veo:
            animate = None
    else:
        click.echo("no VERTEX_KEY_FILE: no clips or targets; still pictures with a centred camera")
    try:
        with connect(s.database_url, autocommit=True) as conn:
            r = render_practice(conn, store_from_settings(s), s, episode_code=episode_code, module=module,
                                out_dir=Path(out) / episode_code, gemini=gemini, animate=animate,
                                actor=_identity(actor))
    except (PracticeError, ImageError, LiveRenderError, ProviderError) as exc:
        raise click.ClickException(str(exc)) from None
    for note in r["notes"]:
        click.echo(f"  {note}")
    click.echo(f"  {len(r['targets'])} targets found in the art")
    click.echo(f"practice video ({r['seconds']}s, ~${r['cost']:.2f}): {r['file']}")


@course.command("practice-grade")
@click.argument("episode_code")
@click.option("--module", default="M3", show_default=True, type=click.Choice(["M3", "M7"]))
def course_practice_grade(episode_code: str, module: str) -> None:
    """Agent 4 watches the practice preview and grades it card by card (render service, Gemini)."""
    from app.adapters.http import ProviderError
    from app.adapters.vertex import GeminiVertex, ServiceAccountToken
    from app.control.practice import PracticeError, grade_practice
    from app.db import connect

    s = get_settings()
    if not s.vertex_key_file:
        raise click.ClickException("VERTEX_KEY_FILE is not set; run this in the render service")
    try:
        gemini = GeminiVertex(ServiceAccountToken(s.vertex_key_file, timeout=60), project=s.google_cloud_project or "",
                              location=s.google_cloud_location, timeout=s.provider_timeout_seconds,
                              usd_per_mtok_in=s.gemini_usd_per_mtok_in, usd_per_mtok_out=s.gemini_usd_per_mtok_out)
        with connect(s.database_url, autocommit=True) as conn:
            g = grade_practice(conn, gemini, s, episode_code=episode_code, module=module,
                               report_dir=Path("build/course"))
    except (ProviderError, PracticeError) as exc:
        raise click.ClickException(str(exc)) from None
    click.echo(f"Agent 4 · {g['result'].upper()}: {g['passed']}/{g['graded']} cards, "
               f"{(g['improvement'] or 'not compared').replace('_', ' ')} than the current cut (~${g['cost']:.3f})")
    for x in g["what_improved"]:
        click.echo(f"  better: {x}")
    for x in g["what_got_worse"]:
        click.echo(f"  worse: {x}")
    for c in g["cards"]:
        click.echo(f"  {c['id']} {c['status']:14} {c['note']}")
    for f in g["top_fixes"]:
        click.echo(f"  fix: {f}")
    click.echo(f"scorecard: {g['report']}")


if __name__ == "__main__":
    main()
