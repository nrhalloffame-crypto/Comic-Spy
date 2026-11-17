"""Agent 2 · Script and storyboard.

Input: the verified research-brief revision. Output: storyboard/1 revision recording the
playbook version and format. Live drafting (Instructor + Claude) arrives in Milestone 3.
"""
from __future__ import annotations

from app.config import Providers
from app.workers import fixtures
from app.workers.base import Blocked, Context, Done, register_revision


class ScriptHandler:
    def produce(self, ctx: Context):
        brief_status = ctx.conn.execute("SELECT handoff_status FROM document_revisions WHERE id = %s",
                                        (ctx.claim.input_revision_id,)).fetchone()[0]
        if brief_status != "verified":
            raise Blocked("research", f"brief revision {ctx.claim.input_revision_id} is {brief_status}, not verified")
        code, number, publisher, character = ctx.conn.execute(
            "SELECT episode_code, slate_number, publisher, character FROM episodes WHERE id = %s",
            (ctx.claim.episode_id,)).fetchone()
        version = fixtures.playbook_version(ctx.settings)
        ctx.log("read playbook", path=str(ctx.settings.playbook_path.name), version=version)
        if ctx.settings.providers is not Providers.fixture:
            raise Blocked("operator", "live script drafting is not wired yet (Milestone 3: Instructor + Claude)")
        return fixtures.storyboard(code, number, f"{publisher} · {character}", ctx.claim.input_revision_id, version)

    def register(self, ctx: Context, sb) -> Done:
        rev_id, _ = register_revision(ctx, "storyboard", sb.schema_version, sb.model_dump(mode="json"),
                                      sb.status.value, input_revision_id=ctx.claim.input_revision_id,
                                      playbook_version=sb.playbook_version,
                                      format_id=sb.format_id.value if sb.format_id else None)
        ctx.conn.execute("UPDATE episodes SET current_storyboard_revision_id = %s, format_id = %s WHERE id = %s",
                         (rev_id, sb.format_id.value if sb.format_id else None, ctx.claim.episode_id))
        if sb.status.value != "ready_for_production":
            return Done(revision_id=rev_id, block=(sb.blocker_owner.value, f"{sb.status.value}: {sb.blocker}"))
        return Done(revision_id=rev_id, next_stages=("animatic",))
