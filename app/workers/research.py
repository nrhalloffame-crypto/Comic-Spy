"""Agent 1 · Research and fact-checking.

Input: the slate topic. Output: research_brief/1 revision plus claim rows; next stages are
script (Agent 2) and merchandising (Agent 6), as in the Playbook flow.
Live research (Claude + Firecrawl deep-research) arrives in Milestone 3; until then live
mode blocks with a clear owner instead of guessing.
"""
from __future__ import annotations

from app.config import Providers
from app.workers import fixtures
from app.workers.base import Blocked, Context, Done, register_revision


class ResearchHandler:
    def produce(self, ctx: Context):
        row = ctx.conn.execute(
            """SELECT e.episode_code, e.slate_number, e.character, c.film, c.url, e.comic_lead
               FROM episodes e JOIN source_clips c ON c.id = e.source_clip_id WHERE e.id = %s""",
            (ctx.claim.episode_id,)).fetchone()
        if ctx.settings.providers is not Providers.fixture:
            raise Blocked("operator", "live research providers are not wired yet (Milestone 3: Claude + Firecrawl)")
        brief = fixtures.research_brief(*row)
        ctx.log("fixture brief prepared", claims=len(brief.claims))
        return brief

    def register(self, ctx: Context, brief) -> Done:
        content = brief.model_dump(mode="json")
        rev_id, _ = register_revision(ctx, "research_brief", brief.schema_version, content, brief.status)
        for c in brief.claims:
            ctx.conn.execute(
                """INSERT INTO claims (episode_id, brief_revision_id, claim_key, statement, claim_kind,
                                       verification_status, screen_title, screen_release, screen_locator,
                                       comic_title, comic_issue, comic_continuity, comic_locator, evidence, gap)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, '[]', %s)""",
                (ctx.claim.episode_id, rev_id, c.claim_id, c.statement, c.kind.value, c.status.value,
                 c.screen.film if c.screen else None, c.screen.release_or_cut if c.screen else None,
                 (c.screen.timestamp_start or c.screen.scene_locator) if c.screen else None,
                 c.comic.title if c.comic else None, c.comic.issue if c.comic else None,
                 str(c.comic.continuity.value if hasattr(c.comic.continuity, "value") else c.comic.continuity)
                 if c.comic else None,
                 (c.comic.page or c.comic.scene_locator) if c.comic else None, c.gap))
        ctx.conn.execute("UPDATE episodes SET current_brief_revision_id = %s WHERE id = %s",
                         (rev_id, ctx.claim.episode_id))
        if brief.status != "verified":
            unresolved = [c.claim_id for c in brief.claims if c.status.value != "verified"]
            return Done(revision_id=rev_id, block=("research", f"needs_research: unresolved claims {unresolved}"))
        return Done(revision_id=rev_id, next_stages=("script", "merchandising"))
