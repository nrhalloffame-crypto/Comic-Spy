"""Lead · Obsidian episode summary (Implementation Guide §5.4).

Writes one Markdown summary per episode under vault/episodes/ linking the exact brief,
storyboard, render, review, approval and release records, and registers it as an
episode_summary revision. Fixture runs write to vault/episodes/_fixtures/ so they never
collide with real episode notes. GBrain indexing of editor-reviewed lessons arrives in
Milestone 4.
"""
from __future__ import annotations

import hashlib

from app.config import Providers
from app.workers.base import Context, Done, register_revision


def _summary(ctx: Context) -> tuple[str, dict]:
    q = ctx.conn.execute
    code, number, publisher, character, topic, fmt = q(
        "SELECT episode_code, slate_number, publisher, character, topic, format_id FROM episodes WHERE id = %s",
        (ctx.claim.episode_id,)).fetchone()
    release = q("""SELECT rl.id, rl.youtube_video_id, rl.render_sha256, rl.status, ap.id, ap.approver_identity,
                          ap.render_id
                   FROM releases rl JOIN approvals ap ON ap.id = rl.approval_id WHERE rl.id = %s""",
                (ctx.claim.input_release_id,)).fetchone()
    revisions = q("""SELECT d.kind, r.id, r.revision, r.content_sha256 FROM document_revisions r
                     JOIN documents d ON d.id = r.document_id WHERE d.episode_id = %s ORDER BY r.id""",
                  (ctx.claim.episode_id,)).fetchall()
    reviews = q("""SELECT v.stage, v.decision, v.render_id FROM reviews v JOIN renders r ON r.id = v.render_id
                   WHERE r.episode_id = %s ORDER BY v.id""", (ctx.claim.episode_id,)).fetchall()
    links = {
        "revisions": [{"kind": k, "revision_id": i, "revision": n, "sha256": s} for k, i, n, s in revisions],
        "reviews": [{"stage": s, "decision": d, "render_id": r} for s, d, r in reviews],
        "approval": {"id": release[4], "editor": release[5], "render_id": release[6], "render_sha256": release[2]},
        "release": {"id": release[0], "video_id": release[1], "status": release[3]},
    }
    fixture = not ctx.live
    lines = [
        "---",
        f"episode: {code}",
        f"slate_number: {number}",
        f"format: {fmt or 'none'}",
        f"tags: [comic-spy, {publisher.lower().replace(' ', '-')}, {character.lower().replace(' ', '-')}]",
        f"fixture: {str(fixture).lower()}",
        "outcome: uploaded_private",
        "---",
        f"# {code} · {topic}",
        "",
        "## Exact revisions",
        *[f"- {r['kind']} r{r['revision']} (id {r['revision_id']}, sha256 {r['sha256'][:12]})" for r in links["revisions"]],
        "",
        "## Reviews",
        *[f"- {r['stage']}: {r['decision']} (render {r['render_id']})" for r in links["reviews"]],
        "",
        "## Approval and release",
        f"- Approved by {release[5]} for render {release[6]} (sha256 {release[2][:12]})",
        f"- Release {release[0]}: {release[3]}, video {release[1]}",
        "",
        "## Agent work summaries",
        *_work_summaries(ctx),
        "",
        "## Seven-day results",
        "- Not available yet." if not fixture else "- FIXTURE: no real results.",
    ]
    return "\n".join(lines) + "\n", links


def _work_summaries(ctx: Context) -> list[str]:
    """What each agent said it did, decided and left open (job_summaries, oldest first)."""
    rows = ctx.conn.execute(
        """SELECT stage, outcome, author, what_i_did, key_decisions, open_issues, rules, lesson_proposed
           FROM job_summaries WHERE episode_id = %s ORDER BY id""", (ctx.claim.episode_id,)).fetchall()
    out = []
    for stage, outcome, author, did, decisions, issues, rules, lesson in rows:
        out.append(f"- **{stage}** ({outcome}{', by code' if author == 'code' else ''}): {did}")
        out += [f"  - Decision: {d}" for d in decisions or []]
        out += [f"  - Open issue: {i}" for i in issues or []]
        applied = [r["id"] for r in rules or [] if r.get("status") == "applied"]
        if applied:
            out.append(f"  - Rules applied: {', '.join(applied)}")
        if lesson:
            out.append(f"  - Lesson proposed: {lesson}")
    return out or ["- None recorded."]


class MemoryHandler:
    def produce(self, ctx: Context):
        text, links = _summary(ctx)
        folder = ctx.settings.vault_path / "episodes"
        if not ctx.live:
            folder = folder / "_fixtures"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{ctx.claim.episode_code}.md"
        path.write_text(text, encoding="utf-8")
        sha = hashlib.sha256(text.encode()).hexdigest()
        ctx.log("wrote episode summary", path=str(path), sha256=sha[:12])
        return {"path": str(path.relative_to(ctx.settings.vault_path)), "markdown_sha256": sha, "links": links}

    def register(self, ctx: Context, summary: dict) -> Done:
        rev_id, _ = register_revision(ctx, "episode_summary", "episode_summary/1", summary, "approved")
        return Done(revision_id=rev_id, output_keys=(summary["path"],))
