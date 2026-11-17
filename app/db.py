"""PostgreSQL access and the migration runner.

Migrations are plain SQL files in db/migrations named NNNN_description.sql. Each file is
applied in its own transaction together with its schema_migrations row, under an advisory
lock so that only one runner applies migrations at a time. A changed checksum on an
already-applied file stops the run: fix forward with a new migration instead.
"""
from __future__ import annotations

import hashlib
import re
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from .config import REPO_ROOT

MIGRATIONS_DIR = REPO_ROOT / "db" / "migrations"
_NAME = re.compile(r"^(\d{4})_[a-z0-9_]+\.sql$")
_LOCK_KEY = 0x0C0_1C5B  # arbitrary, stable advisory-lock key for migrations


@dataclass(frozen=True)
class Migration:
    version: str
    name: str
    path: Path
    sha256: str

    @property
    def sql(self) -> str:
        return self.path.read_text(encoding="utf-8")


class MigrationError(RuntimeError):
    pass


def discover(directory: Path = MIGRATIONS_DIR) -> list[Migration]:
    found = []
    for path in sorted(directory.glob("*.sql")):
        m = _NAME.match(path.name)
        if not m:
            raise MigrationError(f"bad migration file name: {path.name}")
        found.append(Migration(m.group(1), path.name, path, hashlib.sha256(path.read_bytes()).hexdigest()))
    versions = [m.version for m in found]
    if len(versions) != len(set(versions)):
        raise MigrationError("duplicate migration versions")
    return found


def plan(available: list[Migration], applied: dict[str, str]) -> list[Migration]:
    """Return migrations still to apply. `applied` maps version -> recorded sha256."""
    known = {m.version: m for m in available}
    for version, sha in applied.items():
        if version not in known:
            raise MigrationError(f"database has migration {version} that is not in this checkout")
        if known[version].sha256 != sha:
            raise MigrationError(f"migration {known[version].name} changed after it was applied; add a new migration")
    pending = [m for m in available if m.version not in applied]
    if pending and applied and pending[0].version < max(applied):
        raise MigrationError(f"migration {pending[0].name} is older than the latest applied version")
    return pending


@contextmanager
def connect(url: str, autocommit: bool = False) -> Iterator["object"]:
    import psycopg  # imported lazily so contract tests run without a database driver

    with psycopg.connect(url, autocommit=autocommit, application_name="comic-spy") as conn:
        yield conn


def migrate(url: str, actor: str, directory: Path = MIGRATIONS_DIR) -> list[str]:
    applied_now: list[str] = []
    with connect(url, autocommit=True) as conn:
        conn.execute("SELECT pg_advisory_lock(%s)", (_LOCK_KEY,))
        try:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS schema_migrations (
                       version text PRIMARY KEY, name text NOT NULL, sha256 char(64) NOT NULL,
                       applied_by text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())"""
            )
            applied = dict(conn.execute("SELECT version, sha256 FROM schema_migrations").fetchall())
            for m in plan(discover(directory), applied):
                with conn.transaction():
                    conn.execute(m.sql)
                    conn.execute(
                        "INSERT INTO schema_migrations (version, name, sha256, applied_by) VALUES (%s, %s, %s, %s)",
                        (m.version, m.name, m.sha256, actor),
                    )
                applied_now.append(m.name)
        finally:
            conn.execute("SELECT pg_advisory_unlock(%s)", (_LOCK_KEY,))
    return applied_now


def current_version(url: str) -> str | None:
    with connect(url) as conn:
        if conn.execute("SELECT to_regclass('schema_migrations')").fetchone()[0] is None:
            return None
        return conn.execute("SELECT max(version) FROM schema_migrations").fetchone()[0]
