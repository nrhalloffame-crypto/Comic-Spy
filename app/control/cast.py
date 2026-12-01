"""Cast references: the channel's official look for recurring characters (owner's request, 2026-11-30).

Kristen stays the same in every drawing because her approved reference pictures are attached to every request.
Cast references do the same for other recurring characters (Peter Parker, Flash Thompson): one approved picture
each, in assets/cast/, listed in assets/cast/cast.yaml. When a panel's art direction or Kristen's line names a
character, Agent 3 attaches that character's picture so the face, hair, build and outfit match every other
Short. The pictures are the owner's own approved drawings (cropped from CS-001's panels), so they're registered
as cleared shared assets the first time they're used.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from app.config import REPO_ROOT

CAST_DIR = REPO_ROOT / "assets" / "cast"
CAST_CLEARANCE = "owner-approved cast reference (assets/cast/cast.yaml)"
MAX_PER_PANEL = 2   # Kristen's one or two pictures plus two characters keeps the request well inside the limit


@dataclass(frozen=True)
class CastMember:
    slug: str
    name: str
    aliases: tuple[str, ...]
    file: Path
    look: str           # a short written description, repeated in the prompt
    approved: str       # who approved it and when

    @property
    def asset_key(self) -> str:
        return f"CAST-{self.slug.upper().replace('_', '-')}"


def load_cast(path: Path | None = None) -> list[CastMember]:
    path = path or CAST_DIR / "cast.yaml"
    if not path.is_file():
        return []
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    out = []
    for c in data.get("cast") or []:
        f = path.parent / c["file"]
        if not f.is_file():
            raise FileNotFoundError(f"cast reference {f} is missing")
        out.append(CastMember(c["slug"], c["name"], tuple(c.get("aliases") or [c["name"]]), f,
                              str(c.get("look") or "").strip(), str(c.get("approved") or "")))
    return out


def _named(text: str, member: CastMember) -> bool:
    # Case-sensitive whole words: "Flash" the character, not "a flash of light".
    return any(re.search(rf"(?<![\w-]){re.escape(a)}(?![\w-])", text) for a in member.aliases)


def in_panel(texts: list[str], cast: list[CastMember]) -> list[CastMember]:
    """The cast members a panel shows, in cast order, at most MAX_PER_PANEL."""
    joined = "\n".join(t for t in texts if t)
    return [m for m in cast if _named(joined, m)][:MAX_PER_PANEL]


def reference(conn, store, env: str, member: CastMember, tmp: Path, actor: str) -> tuple[bytes, str]:
    """The member's picture, registered and cleared as a shared asset the first time (idempotent)."""
    from app.adapters.storage import sha256_file, shared_key

    data = member.file.read_bytes()
    sha = sha256_file(member.file)
    key = f"{member.asset_key}-{sha[:12]}"
    row = conn.execute("""SELECT a.id, a.object_key, c.status FROM assets a
                          LEFT JOIN current_asset_clearances c ON c.asset_id = a.id AND c.intended_use = 'production'
                          WHERE a.asset_key = %s""", (key,)).fetchone()
    if row is None:
        object_key = shared_key(env, "cast", f"{member.slug}-{sha[:12]}{member.file.suffix}")
        obj = store.put_immutable(object_key, member.file, "image/png")
        with conn.transaction():
            asset_id = conn.execute(
                """INSERT INTO assets (asset_key, episode_id, kind, object_key, sha256, content_type, byte_size,
                                       provenance, created_by)
                   VALUES (%s, NULL, 'illustration', %s, %s, 'image/png', %s, %s::jsonb, %s)
                   ON CONFLICT (asset_key) DO NOTHING RETURNING id""",
                (key, object_key, obj.sha256, obj.byte_size,
                 json.dumps({"origin": "cast_reference", "character": member.slug, "approved": member.approved}),
                 actor)).fetchone()
            if asset_id:
                conn.execute("""INSERT INTO asset_clearances (asset_id, intended_use, status, reference, decided_by)
                                VALUES (%s, 'production', 'cleared', %s, %s)""", (asset_id[0], CAST_CLEARANCE, actor))
    elif row[2] != "cleared":
        raise ValueError(f"cast reference {key} isn't cleared for production ({row[2] or 'no decision'})")
    return data, "image/png"
