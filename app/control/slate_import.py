"""Load, validate and import the slate (Implementation Guide §3.1).

Validation happens in Python against the slate contract; the import itself is the
`import_slate` database function so it runs atomically under an advisory lock and
preserves holds and production state.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import yaml

from app.contracts.slate import SlateDocument


def load_slate(path: Path) -> tuple[SlateDocument, str]:
    raw = path.read_bytes()
    doc = SlateDocument.model_validate(yaml.safe_load(raw))
    return doc, hashlib.sha256(raw).hexdigest()


def import_slate(conn, path: Path, actor: str) -> dict:
    doc, sha = load_slate(path)
    payload = json.dumps(doc.model_dump(mode="json"))
    with conn.transaction():
        (summary,) = conn.execute("SELECT import_slate(%s::jsonb, %s, %s)", (payload, actor, sha)).fetchone()
    return summary
