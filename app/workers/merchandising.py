"""Agent 6 · Amazon affiliate and merchandising.

Input: the verified research brief. Output: an affiliate/1 package or no_product_match;
the Short continues either way. Live product matching with approved Associates links
arrives in Milestone 4; fixture mode records no_product_match.
"""
from __future__ import annotations

from app.config import Providers
from app.contracts.handoffs import AffiliatePackage
from app.workers.base import Blocked, Context, Done, register_revision


class MerchandisingHandler:
    def produce(self, ctx: Context) -> AffiliatePackage:
        if ctx.settings.providers is not Providers.fixture:
            raise Blocked("operator", "live merchandising is not wired yet (Milestone 4)")
        return AffiliatePackage.model_validate({
            "episode_code": ctx.claim.episode_code, "revision": 1, "placement": "none",
            "no_match_reason": "FIXTURE: product matching runs live in Milestone 4."})

    def register(self, ctx: Context, pkg: AffiliatePackage) -> Done:
        revision = ctx.conn.execute(
            "SELECT coalesce(max(revision), 0) + 1 FROM affiliate_packages WHERE episode_id = %s",
            (ctx.claim.episode_id,)).fetchone()[0]
        ctx.conn.execute(
            """INSERT INTO affiliate_packages (episode_id, revision, placement, no_match_reason, status, decided_by)
               VALUES (%s, %s, 'none', %s, 'proposed', %s)""",
            (ctx.claim.episode_id, revision, pkg.no_match_reason, ctx.worker_id))
        rev_id, _ = register_revision(ctx, "affiliate_package", pkg.schema_version, pkg.model_dump(mode="json"),
                                      "no_product_match", input_revision_id=ctx.claim.input_revision_id)
        return Done(revision_id=rev_id)
