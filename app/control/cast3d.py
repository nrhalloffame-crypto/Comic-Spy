"""3D cast approvals (docs/3D_PIPELINE.md, Phase 2b).

Recurring characters have a `model3d:` recipe in assets/cast/cast.yaml. blender/build_cast.py turns it into
assets3d/cast/<slug>.glb (outside git) and scripts/cast3d.sh renders a turnaround picture into build/render3d/.
The owner approves or rejects each model in the station's Approvals tab, by the file's exact SHA-256. Agent 3
may only use a model whose current file matches the latest approval (`approved_file`), so a rebuilt model has to
be approved again before it can appear in a Short.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from app.adapters.storage import sha256_file
from app.config import REPO_ROOT

CAST_FILE = REPO_ROOT / "assets" / "cast" / "cast.yaml"
MODEL_DIR = REPO_ROOT / "assets3d" / "cast"
PREVIEW_DIR = REPO_ROOT / "build" / "render3d"
SLUG = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
SHA = re.compile(r"^[0-9a-f]{64}$")


class CastError(RuntimeError):
    pass


@dataclass(frozen=True)
class Paths:
    cast: Path = CAST_FILE
    models: Path = MODEL_DIR
    previews: Path = PREVIEW_DIR


def recipes(paths: Paths = Paths()) -> list[dict]:
    """The narrator and cast members that have a 3D recipe, in cast.yaml order."""
    if not paths.cast.is_file():
        return []
    data = yaml.safe_load(paths.cast.read_text(encoding="utf-8")) or {}
    out = []
    for c in (data.get("narrator") or []) + (data.get("cast") or []):
        spec = c.get("model3d")
        if spec and SLUG.match(c.get("slug", "")):
            out.append({"slug": c["slug"], "name": c.get("name", c["slug"]), "file": spec["file"]})
    return out


def preview(slug: str, paths: Paths = Paths()) -> Path | None:
    if not SLUG.match(slug):
        return None
    p = paths.previews / f"turnaround_{slug}.png"
    return p if p.is_file() else None


def latest(conn) -> dict[str, dict]:
    """Each slug's most recent decision."""
    rows = conn.execute(
        """SELECT DISTINCT ON (slug) slug, sha256, decision, note, decided_by, decided_at
           FROM cast3d_decisions ORDER BY slug, id DESC""").fetchall()
    return {r[0]: {"sha256": r[1], "decision": r[2], "note": r[3], "by": r[4], "at": r[5]} for r in rows}


def status(conn, paths: Paths = Paths()) -> list[dict]:
    """Every 3D cast model with its state:
    missing  not built yet (scripts/cast3d.sh make)
    waiting  built, no decision on THIS file yet (new, or rebuilt since the last decision)
    approved the latest decision approves this exact file
    rejected the latest decision rejects this exact file (rebuild with changes, then it waits again)
    """
    decided = latest(conn)
    out = []
    for r in recipes(paths):
        f = paths.models / r["file"]
        sha = sha256_file(f) if f.is_file() else None
        last = decided.get(r["slug"])
        if sha is None:
            state = "missing"
        elif last and last["sha256"] == sha:
            state = last["decision"]
        else:
            state = "waiting"
        out.append({**r, "sha256": sha, "state": state, "last": last,
                    "preview": bool(preview(r["slug"], paths)),
                    "changed_since_approval": bool(last and last["decision"] == "approved" and sha
                                                   and last["sha256"] != sha)})
    return out


def decide(conn, slug: str, sha256: str, decision: str, note: str | None, paths: Paths = Paths()) -> dict:
    """Record the owner's decision on the model file whose fingerprint they were shown."""
    if decision not in ("approved", "rejected"):
        raise CastError("decide approved or rejected")
    note = (note or "").strip() or None
    if decision == "rejected" and not note:
        raise CastError("say what should change")
    if note and len(note) > 2000:
        raise CastError("keep the note under 2000 characters")
    member = next((r for r in recipes(paths) if r["slug"] == slug), None)
    if member is None:
        raise CastError(f"{slug!r} has no 3D recipe in cast.yaml")
    f = paths.models / member["file"]
    if not f.is_file():
        raise CastError(f"{member['file']} isn't built yet: scripts/cast3d.sh make {slug}")
    current = sha256_file(f)
    if not SHA.match(sha256 or "") or sha256 != current:
        raise CastError("the model changed since this page loaded; reload and look at the new turnaround")
    conn.execute("INSERT INTO cast3d_decisions (slug, sha256, decision, note) VALUES (%s, %s, %s, %s)",
                 (slug, current, decision, note))
    return {"slug": slug, "name": member["name"], "sha256": current, "decision": decision}


def approved_file(conn, slug: str, paths: Paths = Paths()) -> Path:
    """The model file for `slug`, only if its current bytes are approved (for Agent 3's 3D path, Phase 5)."""
    member = next((r for r in recipes(paths) if r["slug"] == slug), None)
    if member is None:
        raise CastError(f"{slug!r} has no 3D recipe")
    f = paths.models / member["file"]
    last = latest(conn).get(slug)
    if not f.is_file() or not last or last["decision"] != "approved" or last["sha256"] != sha256_file(f):
        raise CastError(f"{member['name']}'s 3D model isn't approved in its current form (Approvals → 3D cast)")
    return f
