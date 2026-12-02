"""Human editor approval and release records (Implementation Guide §3.5, §5.1).

`approve` is the only way a final cut reaches publishing. It requires:
  * the render to be the episode's final cut with a passing Agent 4 review,
  * the checksum the editor names to equal the render's checksum,
  * an editor login: the database records the connected login as the approver
    (migration 0004) and refuses logins without the cs_editor role.
It then creates the release record (approved metadata snapshot), or updates it when the cut is
re-approved after an invalidation (migration 0005), and queues the publisher.
"""
from __future__ import annotations

import json
import re


class ApprovalError(RuntimeError):
    pass


def release_title(chosen: str | None, options: list[str]) -> str:
    """The editor's title if given (owner, 2026-11-24: titles are the editor's pick), else Agent 2's option 1."""
    if chosen is None:
        return options[0][:100]
    title = " ".join(chosen.split())
    if not title:
        raise ApprovalError("the title is empty")
    if len(title) > 100:
        raise ApprovalError(f"the title is {len(title)} characters; YouTube allows 100")
    if "<" in title or ">" in title:
        raise ApprovalError("YouTube titles can't contain < or >")
    return title


def approve(conn, episode_code: str, render_id: int, render_sha256: str, channel_id: str,
            title: str | None = None) -> dict:
    with conn.transaction():
        editor = conn.execute("SELECT session_user").fetchone()[0]
        row = conn.execute(
            """SELECT e.id, r.kind, r.sha256, r.storyboard_revision_id, sb.content, sb.format_id, e.publisher,
                      e.character, e.slate_number
               FROM renders r JOIN episodes e ON e.id = r.episode_id
               JOIN document_revisions sb ON sb.id = r.storyboard_revision_id
               WHERE r.id = %s AND e.episode_code = %s FOR UPDATE OF e""",
            (render_id, episode_code)).fetchone()
        if row is None:
            raise ApprovalError(f"render {render_id} does not belong to {episode_code}")
        episode_id, kind, sha, _, storyboard, format_id, publisher, character, number = row
        if kind != "final":
            raise ApprovalError(f"render {render_id} is a {kind}, not a final cut")
        if sha != render_sha256:
            raise ApprovalError(f"checksum mismatch: render {render_id} is {sha}, you approved {render_sha256}")
        review = conn.execute(
            "SELECT decision FROM reviews WHERE render_id = %s AND stage = 'final' ORDER BY created_at DESC LIMIT 1",
            (render_id,)).fetchone()
        if not review or review[0] != "pass":
            raise ApprovalError(f"render {render_id} has no passing Editorial review")

        existing = conn.execute(
            "SELECT id, youtube_video_id FROM releases WHERE episode_id = %s AND channel_id = %s FOR UPDATE",
            (episode_id, channel_id)).fetchone()
        if existing and existing[1]:
            raise ApprovalError(f"{episode_code} is already uploaded as {existing[1]}; replacing an uploaded "
                                "video is not supported yet")
        active = conn.execute(
            "SELECT render_id FROM approvals WHERE episode_id = %s AND kind = 'final_release' AND invalidated_at IS NULL",
            (episode_id,)).fetchone()
        if active:
            raise ApprovalError(f"{episode_code} already has an active approval (render {active[0]})")

        approval_id = conn.execute(
            """INSERT INTO approvals (episode_id, render_id, render_sha256, kind, approver_identity)
               VALUES (%s, %s, %s, 'final_release', session_user) RETURNING id""",
            (episode_id, render_id, sha)).fetchone()[0]

        sb = storyboard if isinstance(storyboard, dict) else json.loads(storyboard)
        metadata = {"title": release_title(title, sb["editorial"]["title_options"]),
                    "description": release_description(conn, sb),
                    "playlist": f"{publisher} · {character}", "tags": [publisher, character, "comics", "Shorts"]}
        if existing:  # re-approval after invalidation: same release record, new approval and copy
            release_id = existing[0]
            conn.execute(
                """UPDATE releases SET approval_id = %s, render_sha256 = %s, metadata_snapshot = %s::jsonb,
                       format_id = %s, status = 'planned', upload_session_ref = NULL WHERE id = %s""",
                (approval_id, sha, json.dumps(metadata), format_id, release_id))
        else:
            release_id = conn.execute(
                """INSERT INTO releases (episode_id, channel_id, approval_id, render_sha256, metadata_snapshot, format_id)
                   VALUES (%s, %s, %s, %s, %s::jsonb, %s) RETURNING id""",
                (episode_id, channel_id, approval_id, sha, json.dumps(metadata), format_id)).fetchone()[0]
        conn.execute("UPDATE episodes SET status = 'approved' WHERE id = %s", (episode_id,))
        job_id = conn.execute("SELECT enqueue_job('publish', %s, NULL, NULL, %s)", (episode_id, release_id)).fetchone()[0]
        job_status = conn.execute("SELECT status FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
        if job_status in ("blocked", "exhausted", "cancelled"):  # e.g. blocked earlier on the invalidated approval
            conn.execute("SELECT retry_job(%s, session_user, 1)", (job_id,))
        conn.execute("INSERT INTO audit_log (actor, action, entity, entity_id, detail) VALUES (%s, %s, %s, %s, %s::jsonb)",
                     (editor, "approval.final_release", "episode", episode_code,
                      json.dumps({"render_id": render_id, "render_sha256": sha, "approval_id": approval_id,
                                  "release_id": release_id})))
    return {"approval_id": approval_id, "approved_by": editor, "release_id": release_id, "publish_job_id": job_id}


LICENSES = {"Grand Comics Database": "CC BY-SA 4.0", "Wikipedia": "CC BY-SA 4.0", "Wikidata": "CC0",
            "Open Library": "CC0", "TVmaze": "CC BY-SA 4.0"}


def release_description(conn, sb: dict) -> str:
    """The payoff line, what the art and voice are, and credit for the sources the facts came from."""
    from app.adapters.approved_sources import APPROVED, approved_domain

    brief = conn.execute("SELECT content FROM document_revisions WHERE id = %s",
                         (sb.get("brief_revision_id"),)).fetchone()
    names: list[str] = []
    for claim in ((brief[0] if brief else {}) or {}).get("claims", []):
        if claim.get("status") != "verified":
            continue
        for f in claim.get("findings", []):
            d = approved_domain(f.get("url") or "")
            if d and APPROVED[d][0] not in names:
                names.append(APPROVED[d][0])
    from app.workers import packaging

    head = [sb["editorial"]["payoff"].strip()]
    if packaging.card_on("PK-12"):  # the first two lines carry what a fan would search: character, film, issue
        character = (sb.get("playlist") or "").split("·")[-1].strip()
        search = " · ".join(x for x in (character, sb.get("screen_release", "").strip(),
                                        sb.get("comic_issue", "").strip()) if x)
        head = [search, sb["editorial"]["payoff"].strip()] if search else head
    lines = [*head, "",
             f"Screen: {sb.get('screen_release', '')}".strip(), f"Comic: {sb.get('comic_issue', '')}".strip(), "",
             "Artwork: original illustrated reconstructions, not film frames or comic pages.",
             "Narration: Kristen, Comic Spy's AI narrator."]
    if names:
        lines.append("Facts checked with: " + "; ".join(f"{n} ({LICENSES.get(n, 'see site')})" for n in names) + ".")
    tags = ["#Shorts", "#comics"]
    if packaging.card_on("PK-12"):
        for part in (sb.get("playlist") or "").split("·"):
            tag = "#" + re.sub(r"[^A-Za-z0-9]", "", part)
            if len(tag) > 2 and tag not in tags:
                tags.insert(0, tag)
    lines += ["", " ".join(tags)]
    return "\n".join(lines)[:5000]


def awaiting_approval(conn) -> list[tuple]:
    """Final renders with a passing review and no active approval."""
    return conn.execute(
        """SELECT e.episode_code, r.id, r.sha256, a.object_key
           FROM renders r JOIN episodes e ON e.id = r.episode_id JOIN assets a ON a.id = r.media_asset_id
           WHERE r.kind = 'final'
             AND EXISTS (SELECT 1 FROM reviews v WHERE v.render_id = r.id AND v.stage = 'final' AND v.decision = 'pass')
             AND NOT EXISTS (SELECT 1 FROM approvals ap WHERE ap.render_id = r.id AND ap.invalidated_at IS NULL)
           ORDER BY r.created_at""").fetchall()


def release_channel(conn, settings, episode_code: str) -> str:
    """The channel an approved cut uploads to: YOUTUBE_CHANNEL_ID; fixtures may use the fixture channel."""
    live = conn.execute("SELECT live FROM episodes WHERE episode_code = %s", (episode_code,)).fetchone()
    live = bool(live and live[0]) or settings.providers.value == "live"
    # A live episode is only ever released to the real channel; fixtures may use the fixture channel.
    channel = settings.youtube_channel_id or (None if live else "FIXTURE-CHANNEL")
    if not channel:
        raise ApprovalError("set YOUTUBE_CHANNEL_ID in .env before approving a live episode "
                            "(scripts/youtube_connect.sh adds it)")
    return channel


def approve_newest_animatic(conn, episode_code: str, actor: str, render_id: int | None = None) -> dict:
    """Editor: approve the newest animatic of the current storyboard (render_id, when given, must be it).
    Clears its narration for production and re-queues the final cut if it was waiting."""
    from app.control.queue import retry

    row = conn.execute("""SELECT r.id, r.sha256 FROM renders r JOIN episodes e ON e.id = r.episode_id
                          WHERE e.episode_code = %s AND r.kind = 'animatic'
                            AND r.storyboard_revision_id = e.current_storyboard_revision_id
                          ORDER BY r.id DESC LIMIT 1""", (episode_code,)).fetchone()
    if row is None:
        raise ApprovalError(f"{episode_code} has no animatic for its current storyboard yet")
    newest, sha = row
    if render_id is not None and render_id != newest:
        raise ApprovalError(f"animatic {render_id} is no longer the newest for {episode_code} (now {newest}); "
                            "watch the newest one first")
    cleared = conn.execute("SELECT approve_animatic(%s, %s)", (newest, sha)).fetchone()[0]
    job = conn.execute("""SELECT j.id, j.status FROM jobs j JOIN episodes e ON e.id = j.episode_id
                          WHERE e.episode_code = %s AND j.stage = 'render'
                            AND j.input_revision_id = e.current_storyboard_revision_id
                          ORDER BY j.created_at DESC LIMIT 1""", (episode_code,)).fetchone()
    requeued = None
    if job and job[1] in ("blocked", "exhausted"):
        retry(conn, job[0], actor)
        requeued = job[0]
    return {"render_id": newest, "sha256": sha, "narration_cleared": cleared,
            "final_job": job[0] if job else None, "final_job_status": "requeued" if requeued else (job[1] if job else None)}
