"""Agent 4 · Editorial quality and rights.

Reviews the exact render revision: the stored media must match the render checksum,
technical checks must pass, and for the final cut every manifest asset must be cleared
and captions must be present. The decision is stored as an editorial/1 review.

The final release approval is not made here: the human editor records it against the
render checksum with `comic-spy approve` (app/control/approvals.py).
Inspect AI evaluation of the review rubric arrives in Milestone 3.
"""
from __future__ import annotations

import json

from app.contracts.handoffs import EditorialDecision
from app.workers.base import Blocked, Context, Done, verify_object


def _render(ctx: Context) -> dict:
    row = ctx.conn.execute(
        """SELECT r.id, r.kind, r.sha256, r.checks, r.storyboard_revision_id, r.manifest_revision_id,
                  m.object_key, m.sha256, c.object_key, c.sha256, sb.format_id
           FROM renders r JOIN assets m ON m.id = r.media_asset_id
           LEFT JOIN assets c ON c.id = r.captions_asset_id
           JOIN document_revisions sb ON sb.id = r.storyboard_revision_id
           WHERE r.id = %s""", (ctx.claim.input_render_id,)).fetchone()
    keys = ("id", "kind", "sha256", "checks", "storyboard_revision_id", "manifest_revision_id", "media_key",
            "media_sha", "captions_key", "captions_sha", "format_id")
    return dict(zip(keys, row))


class EditorialHandler:
    def __init__(self, stage: str):
        self.stage = stage  # "animatic" or "final"

    def produce(self, ctx: Context) -> EditorialDecision:
        r = _render(ctx)
        expected_kind = "animatic" if self.stage == "animatic" else "final"
        if r["kind"] != expected_kind:
            raise Blocked("production", f"render {r['id']} is a {r['kind']}, expected {expected_kind}")

        verify_object(ctx, r["media_key"], r["sha256"])  # exact bytes Editorial is reviewing
        ctx.log("verified render bytes", render_id=r["id"], sha256=r["sha256"][:12])
        checks = r["checks"] if isinstance(r["checks"], dict) else json.loads(r["checks"])

        defects: list[tuple[str, str, str]] = []  # (owner, defect, change)
        if checks.get("errors"):
            defects.append(("production", f"technical checks failed: {checks['errors']}", "re-render"))
        release_checks: dict[str, bool] = {}
        if self.stage == "final":
            if not r["captions_key"]:
                defects.append(("production", "captions missing", "export separate captions"))
            else:
                verify_object(ctx, r["captions_key"], r["captions_sha"])
            uncleared = ctx.conn.execute(
                """SELECT e->>'asset_key' FROM document_revisions d, jsonb_array_elements(d.content->'entries') e
                   WHERE d.id = %s AND NOT EXISTS (
                       SELECT 1 FROM assets a JOIN current_asset_clearances ac ON ac.asset_id = a.id
                       WHERE a.asset_key = e->>'asset_key' AND a.sha256 = e->>'sha256'
                         AND ac.intended_use = 'production' AND ac.status = 'cleared')""",
                (r["manifest_revision_id"],)).fetchall()
            if uncleared:
                defects.append(("production", f"assets without clearance: {[u[0] for u in uncleared]}",
                                "clear or replace the assets"))
            release_checks = {"technical": not checks.get("errors"), "captions": bool(r["captions_key"]),
                              "clearance": not uncleared, "checksum": True}

        base = {"episode_code": ctx.claim.episode_code, "render_id": r["id"], "render_sha256": r["sha256"],
                "stage": self.stage, "format_id": r["format_id"]}
        if defects:
            owner, defect, change = defects[0]
            decision = EditorialDecision.model_validate({
                **base, "decision": "revise", "start": 0, "defect": defect, "next_owner": owner,
                "required_change": change})
        else:
            decision = EditorialDecision.model_validate({
                **base, "decision": "pass", "release_checks": release_checks,
                "lesson_note": "FIXTURE review: plumbing check only."})
        ctx.log("decision", decision=decision.decision, defects=len(defects))
        return decision

    def register(self, ctx: Context, d: EditorialDecision) -> Done:
        ctx.conn.execute(
            """INSERT INTO reviews (render_id, stage, decision, reviewer, reviewer_kind, format_id, beat_id,
                                    defect, evidence, next_owner, required_change, release_checks)
               VALUES (%s, %s, %s, %s, 'agent', %s, %s, %s, %s, %s, %s, %s::jsonb)""",
            (d.render_id, d.stage, d.decision, ctx.worker_id, d.format_id.value if d.format_id else None,
             d.beat_id, d.defect, d.evidence, d.next_owner.value if d.next_owner else None, d.required_change,
             json.dumps(d.release_checks) if d.release_checks else None))
        if d.decision != "pass":
            return Done(block=(d.next_owner.value, f"{d.decision}: {d.defect}"))
        if self.stage == "animatic":
            # The approved panel plan is the storyboard revision the animatic was built from.
            sb = ctx.conn.execute("SELECT storyboard_revision_id FROM renders WHERE id = %s",
                                  (d.render_id,)).fetchone()[0]
            return Done(revision_id=sb, next_stages=("render",))
        # Final pass: the episode now waits for the human editor's approval.
        return Done(render_id=d.render_id)
