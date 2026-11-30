"""Use a practice cut as a Short's final cut (the owner's choice, 2026-11-30).

A practice video from the animation course (`build/renders/<code>/practice-*.mp4`) can become the episode's final
cut without being re-rendered: the exact file is stored and fingerprinted, recorded as a new final render, and
queued for Agent 4's full final review (technical, captions, clearance, and Gemini watching it against the
storyboard and claims). Only a cut that passes reaches Approvals, and approval still locks to its checksum.

Runs in the render service (it can read ./build, holds the storage credentials and the worker grants). It reuses
the current final cut's captions and asset manifest, which belong to the same storyboard and narration; a practice
cut with AI video clips is refused, because those clips are not cleared for release.
"""
from __future__ import annotations

import hashlib
import json
import re
import tempfile
from pathlib import Path

from app.config import REPO_ROOT

NAME = re.compile(r"^practice-[A-Za-z0-9]+-a[0-9]+-[0-9]{8}-[0-9]{6}\.mp4$")
MAX_SHORT_SECONDS = 180.0


class PromoteError(RuntimeError):
    """Why a practice cut can't become the final cut; shown to the editor as is."""


def practice_dir(code: str) -> Path:
    return REPO_ROOT / "build" / "renders" / code


def practice_file(code: str, name: str) -> Path:
    """The practice video by file name, only from this Short's own practice folder."""
    name = Path(str(name)).name
    if not NAME.match(name):
        raise PromoteError(f"{name!r} isn't a practice video name (practice-M3-a4-20261122-144207.mp4)")
    path = practice_dir(code) / name
    if not path.is_file():
        raise PromoteError(f"{name} isn't in build/renders/{code}/ on this computer")
    return path


def practice_cuts(conn, episode_id: int) -> list[dict]:
    """Every practice video recorded for this Short, newest first, with its course grade when it has one."""
    rows = conn.execute(
        """SELECT r.id, r.module, r.attempt, r.content, r.created_at,
                  (SELECT g.content FROM course_practice g WHERE g.episode_id = r.episode_id AND g.step = 'grade'
                     AND g.module = r.module AND g.attempt = r.attempt AND g.content->>'render_id' = r.id::text
                   ORDER BY g.id DESC LIMIT 1) AS grade
           FROM course_practice r WHERE r.episode_id = %s AND r.step = 'render' ORDER BY r.id DESC""",
        (episode_id,)).fetchall()
    out = []
    for pid, module, attempt, content, created, grade in rows:
        content = json.loads(content) if isinstance(content, str) else content
        grade = json.loads(grade) if isinstance(grade, str) else grade
        out.append({"practice_id": pid, "module": module, "attempt": attempt,
                    "file": Path(content.get("file", "")).name, "seconds": content.get("seconds"),
                    "clips": content.get("clips") or [], "created_at": created,
                    "grade": None if not grade else {"result": grade.get("result"), "passed": grade.get("passed"),
                                                     "graded": grade.get("graded"),
                                                     "improvement": grade.get("improvement"),
                                                     "summary": grade.get("summary")}})
    return out


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def promote(conn, store, settings, code: str, name: str, requested_by: str) -> dict:
    """Make the named practice video the Short's final cut and queue Agent 4's final review.
    ``conn`` is the render worker's autocommit connection. Returns what happened, for the editor."""
    from app.adapters.storage import episode_key
    from app.workers.render import ffmpeg_build, probe

    path = practice_file(code, name)
    ep = conn.execute("""SELECT e.id, e.live, e.current_storyboard_revision_id, d.revision, d.created_at
                         FROM episodes e LEFT JOIN document_revisions d ON d.id = e.current_storyboard_revision_id
                         WHERE e.episode_code = %s""", (code,)).fetchone()
    if ep is None:
        raise PromoteError(f"{code} is not on the slate")
    episode_id, live, sb_id, sb_rev, sb_created = ep
    if sb_id is None:
        raise PromoteError(f"{code} has no storyboard")

    practice = next((p for p in practice_cuts(conn, episode_id) if p["file"] == path.name), None)
    if practice is None:
        raise PromoteError(f"{path.name} wasn't made by a practice run for {code}")
    if practice["created_at"] < sb_created:
        raise PromoteError(f"{path.name} was made before {code}'s storyboard changed (revision {sb_rev}); its words "
                           "and pictures may not match any more")
    if practice["clips"]:
        raise PromoteError(f"{path.name} contains AI video clips ({', '.join(map(str, practice['clips']))}), which "
                           "aren't cleared for release; use a cut made without Veo")

    base = conn.execute(
        """SELECT r.id, r.manifest_revision_id, r.captions_asset_id, c.object_key, c.sha256
           FROM renders r JOIN assets c ON c.id = r.captions_asset_id
           WHERE r.episode_id = %s AND r.kind = 'final' AND r.storyboard_revision_id = %s
           ORDER BY r.id DESC LIMIT 1""", (episode_id, sb_id)).fetchone()
    if base is None:
        raise PromoteError(f"{code} has no final cut for its current storyboard yet: the practice cut borrows its "
                           "captions and rights list, so render the final cut first")
    base_id, manifest_id, captions_id, captions_key, captions_sha = base

    sha = _sha256(path)
    existing = conn.execute("SELECT id FROM renders WHERE episode_id = %s AND kind = 'final' AND sha256 = %s",
                            (episode_id, sha)).fetchone()
    if existing:
        job = conn.execute("SELECT enqueue_job('editorial_final', %s, NULL, %s)", (episode_id, existing[0])).fetchone()[0]
        return {"render_id": existing[0], "sha256": sha, "review_job": job, "already": True,
                "message": f"{path.name} is already {code}'s final cut (render {existing[0]}); Agent 4's review "
                           f"is job {job}."}

    with tempfile.TemporaryDirectory(prefix="promote-") as tmp:
        captions = store.fetch(captions_key, Path(tmp) / "captions.vtt")
        if _sha256(captions) != captions_sha:
            raise PromoteError("the final cut's captions file doesn't match its recorded checksum")
        checks = probe(settings, path, captions)
    problems = list(checks.errors)
    if checks.duration_seconds > MAX_SHORT_SECONDS:
        problems.append(f"{checks.duration_seconds:.0f} seconds is longer than a Short (3 minutes)")
    if problems:
        raise PromoteError(f"{path.name} failed the final cut's technical checks: {'; '.join(problems)}")

    key = episode_key(settings.app_env.value, code, "final_practice", sb_rev, practice["attempt"], path.name)
    obj = store.put_immutable(key, path, "video/mp4")
    if obj.sha256 != sha:
        raise PromoteError("the stored copy doesn't match the file's checksum; try again")
    asset_key = f"{code}-FINAL-R{sb_rev}-PRACTICE-{practice['module']}-A{practice['attempt']}-{sha[:12]}-MP4"
    provenance = {"origin": "practice", "practice_id": practice["practice_id"], "file": path.name,
                  "requested_by": requested_by, "tool": ffmpeg_build(settings)}
    render_settings = {"promoted_from_practice": practice["practice_id"], "file": path.name,
                       "module": practice["module"], "attempt": practice["attempt"], "base_final_render": base_id,
                       "requested_by": requested_by, "course_grade": practice["grade"]}
    with conn.transaction():   # the asset, the render, the pointer and the review job land together
        asset_id = conn.execute(
            """INSERT INTO assets (asset_key, episode_id, kind, object_key, sha256, content_type, byte_size,
                                   provenance, created_by)
               VALUES (%s, %s, 'render', %s, %s, 'video/mp4', %s, %s::jsonb, 'render')
               ON CONFLICT (asset_key) DO NOTHING RETURNING id""",
            (asset_key, episode_id, key, sha, obj.byte_size, json.dumps(provenance))).fetchone()
        if asset_id is None:
            asset_id = conn.execute("SELECT id FROM assets WHERE asset_key = %s AND sha256 = %s",
                                    (asset_key, sha)).fetchone()
        render_id = conn.execute(
            """INSERT INTO renders (episode_id, kind, storyboard_revision_id, manifest_revision_id, renderer_image,
                                    ffmpeg_build, settings, media_asset_id, captions_asset_id, sha256, checks)
               VALUES (%s, 'final', %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s::jsonb) RETURNING id""",
            (episode_id, sb_id, manifest_id, f"practice:{settings.worker_version}", ffmpeg_build(settings),
             json.dumps(render_settings, default=str), asset_id[0], captions_id, sha,
             checks.model_dump_json())).fetchone()[0]
        conn.execute("UPDATE episodes SET current_render_id = %s WHERE id = %s", (render_id, episode_id))
        job = conn.execute("SELECT enqueue_job('editorial_final', %s, NULL, %s)",
                           (episode_id, render_id)).fetchone()[0]
    return {"render_id": render_id, "sha256": sha, "review_job": job, "already": False, "seconds": checks.duration_seconds,
            "message": f"{path.name} is now {code}'s final cut (render {render_id}, sha256 {sha[:12]}…). Agent 4's "
                       f"final review is queued (job {job}); if it passes, the cut appears in Approvals."}
