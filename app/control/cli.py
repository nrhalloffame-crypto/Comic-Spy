"""Operator CLI: `comic-spy <group> <command>`.

Every command that changes state records the operator identity (OPERATOR_IDENTITY, or
--as). In staging and production each operator connects with their own database role,
so the identity is also enforced by PostgreSQL grants.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import click

from app.config import REPO_ROOT, get_settings


def _identity(explicit: str | None) -> str:
    who = explicit or get_settings().operator_identity
    if not who:
        raise click.UsageError("set OPERATOR_IDENTITY or pass --as for commands that change state")
    return who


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


# --- storage -----------------------------------------------------------------

@main.group()
def storage() -> None:
    """Private media storage."""


@storage.command("check")
def storage_check() -> None:
    """Verify private storage is reachable and writable."""
    from app.adapters.storage import store_from_settings

    store_from_settings(get_settings()).readiness()
    click.echo("storage ready")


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


@scheduling.command("resume")
@click.option("--as", "actor")
def scheduling_resume(actor: str | None) -> None:
    from app.control.scheduler import set_paused
    from app.db import connect

    with connect(get_settings().database_url) as conn:
        set_paused(conn, False, _identity(actor))
    click.echo("scheduling resumed")


if __name__ == "__main__":
    main()
