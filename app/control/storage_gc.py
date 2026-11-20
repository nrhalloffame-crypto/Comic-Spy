"""Storage cleanup (Implementation Guide §3.3).

Workers write each attempt to its own immutable key and register it in the same transaction
that accepts the job's output. An attempt that loses its lease or fails after uploading leaves
objects that no record refers to. `gc` finds episode objects that no asset references and that
are older than the retention period, and deletes them only with --apply. Shared references
(Kristen poses, fixtures) are never candidates.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Iterable

from app.adapters.storage import ObjectStore


@dataclass
class GcReport:
    scanned: int = 0
    referenced: int = 0
    too_recent: int = 0
    candidates: list[tuple[str, str]] = field(default_factory=list)  # (key, age)
    deleted: int = 0
    applied: bool = False


def select_unreferenced(objects: Iterable[tuple[str, datetime]], referenced: set[str], older_than: timedelta,
                        now: datetime) -> GcReport:
    rep = GcReport()
    for key, modified in objects:
        rep.scanned += 1
        if key in referenced:
            rep.referenced += 1
        elif now - modified < older_than:
            rep.too_recent += 1
        else:
            rep.candidates.append((key, str(now - modified).split(".")[0]))
    return rep


def gc(conn, store: ObjectStore, env: str, older_than_days: int, apply: bool, actor: str,
       now: datetime | None = None) -> GcReport:
    if older_than_days < 1:
        raise ValueError("retention must be at least one day")
    now = now or datetime.now(timezone.utc)
    referenced = {row[0] for row in conn.execute("SELECT object_key FROM assets").fetchall()}
    rep = select_unreferenced(store.list_keys(f"{env}/episodes/"), referenced, timedelta(days=older_than_days), now)
    if apply and rep.candidates:
        for key, _ in rep.candidates:
            store.delete(key)
            rep.deleted += 1
        conn.execute(
            "INSERT INTO audit_log (actor, action, entity, detail) VALUES (%s, 'storage.gc', 'storage', %s::jsonb)",
            (actor, json.dumps({"deleted": [k for k, _ in rep.candidates], "older_than_days": older_than_days})))
    rep.applied = apply
    return rep
