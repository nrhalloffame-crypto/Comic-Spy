"""Worker runner shared by every stage (Implementation Guide §1.2, §3.2-3.4, §4.1).

A stage handler has two parts:
  * ``produce(ctx)``  does the slow work (provider calls, rendering) outside any database
    transaction and uploads files to immutable, attempt-specific storage keys.
  * ``register(ctx, produced)`` runs inside one transaction: it records revisions, assets,
    renders or reviews and returns a ``Done``. The runner then calls ``complete_job`` in the
    same transaction, so outputs and the next stage are committed together or not at all.

A worker that loses its lease while working cannot commit: ``complete_job`` rejects its
token and the transaction rolls back. Its uploaded objects stay unreferenced until cleanup.
"""
from __future__ import annotations

import hashlib
import json
import logging
import socket
import tempfile
import threading
import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Protocol

from app.adapters.storage import ObjectStore, episode_key, sha256_file
from app.config import Settings
from app.control import queue
from app.control.queue import Claim, StaleClaim

log = logging.getLogger("comic_spy.worker")


# ---------------------------------------------------------------------------
# Outcomes
# ---------------------------------------------------------------------------

class TransientError(RuntimeError):
    """Retry with backoff (timeouts, rate limits, provider 5xx)."""


class Blocked(RuntimeError):
    """Needs a person or another stage: missing evidence, media, clearance or approval."""

    def __init__(self, owner: str, detail: str, *, provider_calls: int = 0, cost: float = 0.0):
        super().__init__(detail)
        self.owner = owner
        self.detail = detail
        self.provider_calls = provider_calls  # spend so far, recorded on the blocked attempt
        self.cost = cost


@dataclass(frozen=True)
class Done:
    revision_id: int | None = None
    render_id: int | None = None
    release_id: int | None = None
    next_stages: tuple[str, ...] = ()
    output_keys: tuple[str, ...] = ()
    provider_calls: int = 0
    cost: float = 0.0
    # Record the outputs but stop here and route to an owner (e.g. a needs_research brief).
    block: tuple[str, str] | None = None
    # The agent's checked work summary (app/knowledge/report.py). Code-only stages leave it None and the
    # runner writes one from the job's log.
    summary: dict | None = None


@dataclass
class Context:
    conn: Any
    settings: Settings
    store: ObjectStore
    claim: Claim
    worker_id: str
    workdir: Path
    entries: list[dict] = field(default_factory=list)

    def log(self, msg: str, **fields) -> None:
        entry = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "msg": msg, **fields}
        self.entries.append(entry)
        log.info("job=%s attempt=%s stage=%s %s %s", self.claim.job_id, self.claim.attempt_no,
                 self.claim.stage, msg, json.dumps(fields, default=str) if fields else "")

    def key(self, revision: int, filename: str) -> str:
        return episode_key(self.settings.app_env.value, self.claim.episode_code, self.claim.stage,
                           revision, self.claim.attempt_no, filename)

    @property
    def live(self) -> bool:
        """Real providers for this episode: a live episode, or PROVIDERS=live for every episode."""
        from app.config import Providers
        if self.settings.providers is Providers.live:
            return True
        row = self.conn.execute("SELECT live FROM episodes WHERE id = %s", (self.claim.episode_id,)).fetchone()
        return bool(row and row[0])

    @property
    def attempt_id(self) -> int:
        return self.conn.execute("SELECT id FROM job_attempts WHERE claim_token = %s",
                                 (self.claim.claim_token,)).fetchone()[0]


class Handler(Protocol):
    def produce(self, ctx: Context) -> Any: ...
    def register(self, ctx: Context, produced: Any) -> Done: ...


# ---------------------------------------------------------------------------
# Registration helpers used inside register()
# ---------------------------------------------------------------------------

def canonical_sha(content: dict) -> str:
    return hashlib.sha256(json.dumps(content, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def register_revision(ctx: Context, kind: str, schema_version: str, content: dict, handoff_status: str, *,
                      input_revision_id: int | None = None, playbook_version: str | None = None,
                      format_id: str | None = None) -> tuple[int, int]:
    """Append an immutable revision to the episode's document of `kind`. Returns (id, revision)."""
    conn, episode_id = ctx.conn, ctx.claim.episode_id
    conn.execute("INSERT INTO documents (episode_id, kind) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                 (episode_id, kind))
    doc_id = conn.execute("SELECT id FROM documents WHERE episode_id = %s AND kind = %s",
                          (episode_id, kind)).fetchone()[0]
    # Serialize revision numbering per document (no row lock: workers may not UPDATE documents).
    conn.execute("SELECT pg_advisory_xact_lock(%s::int, %s::int)", (0x0C5D, doc_id))
    revision = conn.execute("SELECT coalesce(max(revision), 0) + 1 FROM document_revisions WHERE document_id = %s",
                            (doc_id,)).fetchone()[0]
    rev_id = conn.execute(
        """INSERT INTO document_revisions (document_id, revision, schema_version, input_revision_id, handoff_status,
                                           playbook_version, format_id, content, content_sha256, created_by,
                                           job_attempt_id)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s) RETURNING id""",
        (doc_id, revision, schema_version, input_revision_id, handoff_status, playbook_version, format_id,
         json.dumps(content, default=str), canonical_sha(content), ctx.worker_id, ctx.attempt_id),
    ).fetchone()[0]
    ctx.log("registered revision", kind=kind, revision=revision, revision_id=rev_id)
    return rev_id, revision


def register_asset(ctx: Context, asset_key: str, object_key: str, sha256: str, size: int, kind: str,
                   content_type: str, provenance: dict, *, shared: bool = False) -> int:
    asset_id = ctx.conn.execute(
        """INSERT INTO assets (asset_key, episode_id, kind, object_key, sha256, content_type, byte_size, provenance, created_by)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s)
           ON CONFLICT (asset_key) DO NOTHING RETURNING id""",
        (asset_key, None if shared else ctx.claim.episode_id, kind, object_key, sha256, content_type, size,
         json.dumps(provenance), ctx.worker_id),
    ).fetchone()
    if asset_id is None:  # shared asset registered earlier: must be the same bytes
        asset_id, existing_sha = ctx.conn.execute("SELECT id, sha256 FROM assets WHERE asset_key = %s",
                                                  (asset_key,)).fetchone()
        if existing_sha != sha256:
            raise Blocked("production", f"asset {asset_key} already registered with a different checksum")
        return asset_id
    ctx.log("registered asset", asset_key=asset_key, object_key=object_key, sha256=sha256[:12])
    return asset_id[0]


def upload(ctx: Context, path: Path, revision: int, content_type: str) -> tuple[str, str, int]:
    key = ctx.key(revision, path.name)
    obj = ctx.store.put_immutable(key, path, content_type)
    ctx.log("uploaded", object_key=key, sha256=obj.sha256[:12], bytes=obj.byte_size)
    return key, obj.sha256, obj.byte_size


def verify_object(ctx: Context, object_key: str, expected_sha: str) -> Path:
    """Fetch a stored object and confirm its checksum before using it."""
    dest = ctx.workdir / Path(object_key).name
    ctx.store.fetch(object_key, dest)
    actual = sha256_file(dest)
    if actual != expected_sha:
        raise Blocked("production", f"checksum mismatch for {object_key}: stored {actual[:12]}, "
                                    f"recorded {expected_sha[:12]}")
    return dest


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------

class _Heartbeat(threading.Thread):
    """Renews the lease on its own connection while produce() runs."""

    def __init__(self, connect: Callable, c: Claim, lease_seconds: int):
        super().__init__(daemon=True)
        self.connect, self.c, self.lease = connect, c, lease_seconds
        self.stop = threading.Event()
        self.lost = False

    def run(self) -> None:
        with self.connect() as conn:
            while not self.stop.wait(max(5, self.lease // 3)):
                if not queue.heartbeat(conn, self.c, self.lease):
                    self.lost = True
                    return


def default_worker_id() -> str:
    return f"{socket.gethostname()}:{threading.get_ident()}"


def run_one(connect: Callable, settings: Settings, store: ObjectStore, handlers: dict[str, Handler],
            stages: list[str], worker_id: str | None = None) -> Claim | None:
    """Claim and run one job. Returns the claim, or None when nothing is runnable."""
    worker_id = worker_id or default_worker_id()
    with connect() as conn:
        c = queue.claim(conn, stages, worker_id, settings.worker_version, settings.lease_seconds)
        if c is None:
            return None
        handler = handlers[c.stage]
        settings.render_tmp_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=settings.render_tmp_dir) as tmp:
            ctx = Context(conn, settings, store, c, worker_id, Path(tmp))
            ctx.log("claimed", episode=c.episode_code, attempt=c.attempt_no, input_revision=c.input_revision_id,
                    input_render=c.input_render_id, input_release=c.input_release_id)
            beat = _Heartbeat(lambda: connect(), c, settings.lease_seconds)
            beat.start()
            started = time.monotonic()
            try:
                produced = handler.produce(ctx)
                beat.stop.set()
                used_mb = sum(f.stat().st_size for f in ctx.workdir.rglob("*") if f.is_file()) / 2**20
                if used_mb > settings.render_tmp_max_mb:
                    raise Blocked("operator", f"scratch use {used_mb:.0f} MB exceeds RENDER_TMP_MAX_MB "
                                              f"({settings.render_tmp_max_mb} MB)")
                with conn.transaction():
                    done = handler.register(ctx, produced)
                    if done.block:
                        owner, detail = done.block
                        ctx.log("blocked", owner=owner, detail=detail)
                        _summarize(ctx, "blocked", done.summary, detail=f"{owner}: {detail}")
                        queue.block(conn, c, owner, detail, ctx.entries, done.provider_calls, done.cost)
                        return c
                    _summarize(ctx, "succeeded", done.summary)
                    ctx.log("completed", seconds=round(time.monotonic() - started, 2),
                            next_stages=list(done.next_stages))
                    queue.complete(conn, c, revision_id=done.revision_id, render_id=done.render_id,
                                   release_id=done.release_id, next_stages=list(done.next_stages),
                                   output_keys=list(done.output_keys), log=ctx.entries,
                                   provider_calls=done.provider_calls, cost=done.cost)
            except StaleClaim:
                log.warning("job=%s attempt=%s lost its lease; output discarded", c.job_id, c.attempt_no)
            except Blocked as b:
                ctx.log("blocked", owner=b.owner, detail=b.detail)

                def _block(b=b):
                    with conn.transaction():
                        _summarize(ctx, "blocked", getattr(b, "summary", None), detail=f"{b.owner}: {b.detail}")
                        queue.block(conn, c, b.owner, b.detail, ctx.entries, b.provider_calls, b.cost)
                _settle(_block)
            except TransientError as exc:
                ctx.log("transient failure", error=str(exc))
                _settle(lambda: queue.fail(conn, c, str(exc), True, ctx.entries))
            except Exception as exc:  # unexpected: stop retrying and route to the stage owner
                ctx.log("failed", error=repr(exc), trace=traceback.format_exc(limit=5))
                _settle(lambda: queue.fail(conn, c, repr(exc), False, ctx.entries))
            finally:
                beat.stop.set()
    return c


def _summarize(ctx: Context, outcome: str, summary: dict | None, *, detail: str | None = None) -> None:
    """Every finished job leaves a work summary: the agent's own, or one written from the job's log."""
    from app.knowledge.record import record_summary
    from app.knowledge.report import code_summary

    author = "agent" if summary else "code"
    if summary is None:
        summary = code_summary(ctx.claim.stage, ctx.entries, outcome=outcome, detail=detail)
    elif detail and detail not in summary.get("open_issues", []):
        summary = {**summary, "open_issues": [*summary.get("open_issues", []), detail]}
    record_summary(ctx.conn, attempt_id=ctx.attempt_id, episode_id=ctx.claim.episode_id, stage=ctx.claim.stage,
                   outcome=outcome, author=author, summary=summary)


def _settle(action: Callable[[], Any]) -> None:
    try:
        action()
    except StaleClaim:
        log.warning("lease lost before the failure could be recorded; the next claim will retry")


def run_until_idle(connect: Callable, settings: Settings, store: ObjectStore, handlers: dict[str, Handler],
                   stages: list[str] | None = None, max_jobs: int = 200) -> list[Claim]:
    stages = stages or list(handlers)
    ran: list[Claim] = []
    while len(ran) < max_jobs:
        c = run_one(connect, settings, store, handlers, stages)
        if c is None:
            break
        ran.append(c)
    return ran
