"""Agent 4 · Editorial quality and rights.

Reviews the exact render revision: the stored media must match the render checksum,
technical checks must pass, and for the final cut every manifest asset must be cleared
and captions must be present. The decision is stored as an editorial/1 review.

The final release approval is not made here: the human editor records it against the
render checksum with `comic-spy approve` (app/control/approvals.py).
For live episodes the final cut is also watched by Gemini against the storyboard, the verified claims
and the rubric in app/workers/review.py (runs in the render service, which holds the Vertex key).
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
    def __init__(self, stage: str, gemini=None):
        self.stage = stage  # "animatic" or "final"
        self.gemini = gemini  # tests inject a fake; otherwise built from the render service's Vertex key

    def produce(self, ctx: Context) -> EditorialDecision:
        r = _render(ctx)
        expected_kind = "animatic" if self.stage == "animatic" else "final"
        if r["kind"] != expected_kind:
            raise Blocked("production", f"render {r['id']} is a {r['kind']}, expected {expected_kind}")

        media = verify_object(ctx, r["media_key"], r["sha256"])  # exact bytes Editorial is reviewing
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

        lesson = "FIXTURE review: plumbing check only."
        self.calls, self.cost, self.summary = 0, 0.0, None
        if self.stage == "final" and ctx.live and not defects:
            checks_ai, found, lesson = self._watch(ctx, r, media)
            release_checks.update(checks_ai)
            defects += [(d["owner"], d["defect"], d["required_change"], d["beat_id"], d["start"]) for d in found]

        base = {"episode_code": ctx.claim.episode_code, "render_id": r["id"], "render_sha256": r["sha256"],
                "stage": self.stage, "format_id": r["format_id"]}
        if defects:
            owner, defect, change, *where = defects[0]
            beat, start = (where + [None, 0])[:2] if where else (None, 0)
            more = f" (+{len(defects) - 1} more: " + "; ".join(d[1][:80] for d in defects[1:4]) + ")" \
                if len(defects) > 1 else ""
            decision = EditorialDecision.model_validate({
                **base, "decision": "revise", "beat_id": beat, "start": start if beat is None else None,
                "defect": (defect + more)[:1000], "next_owner": owner, "required_change": change,
                "lesson_note": lesson if ctx.live else None})
        else:
            decision = EditorialDecision.model_validate({
                **base, "decision": "pass", "release_checks": release_checks, "lesson_note": lesson})
        ctx.log("decision", decision=decision.decision, defects=len(defects))
        return decision

    def _watch(self, ctx: Context, r: dict, media) -> tuple[dict, list[dict], str | None]:
        """Gemini watches the exact final cut against the storyboard, verified claims and rubric."""
        from app.adapters.http import ProviderError
        from app.adapters.vertex import GeminiVertex, ServiceAccountToken
        from app.contracts.handoffs import ResearchBrief, Storyboard
        from app.knowledge.brief import build_briefing
        from app.knowledge.report import check_summary
        from app.knowledge.report import normalize as normalize_summary
        from app.workers.review import build_prompt, parse_review, rubric_for, rule_report_text
        from app.workers.script import verified_claims

        s = ctx.settings
        if self.gemini is None and not s.vertex_key_file:
            raise Blocked("operator", "VERTEX_KEY_FILE is not set; editorial review runs in the render service")
        sb_content, settings = ctx.conn.execute(
            "SELECT d.content, r.settings FROM renders r JOIN document_revisions d ON d.id = r.storyboard_revision_id "
            "WHERE r.id = %s", (r["id"],)).fetchone()
        sb = Storyboard.model_validate(sb_content)
        brief = ctx.conn.execute("SELECT content FROM document_revisions WHERE id = %s",
                                 (sb.brief_revision_id,)).fetchone()[0]
        briefing = build_briefing(ctx.conn, s, "editorial_final", ctx.claim.episode_id,
                                  attempt_id=lambda: ctx.attempt_id, extra=sb.editorial.narration[:1500])
        script_rules = ctx.conn.execute(
            """SELECT rules FROM job_summaries WHERE episode_id = %s AND stage = 'script' AND author = 'agent'
               ORDER BY id DESC LIMIT 1""", (ctx.claim.episode_id,)).fetchone()
        ctx.log("briefed", search=briefing.mode, rules=briefing.rule_ids, error=briefing.error,
                script_rule_report=bool(script_rules))
        rules = f"{briefing.text()}\n\n{rule_report_text(script_rules[0] if script_rules else [])}"
        prompt = build_prompt(sb, verified_claims(ResearchBrief.model_validate(brief)),
                              (settings or {}).get("timeline"), rules)
        gemini = self.gemini or GeminiVertex(
            ServiceAccountToken(s.vertex_key_file, timeout=60), project=s.google_cloud_project or "",
            location=s.google_cloud_location, timeout=s.provider_timeout_seconds,
            usd_per_mtok_in=s.gemini_usd_per_mtok_in, usd_per_mtok_out=s.gemini_usd_per_mtok_out)
        ask, problems = prompt, []
        for attempt in (1, 2):
            self.calls += 1
            try:
                res = gemini.json_from_media(s.reference_model, media.read_bytes(), "video/mp4", ask)
            except ProviderError as exc:
                self.cost += exc.cost
                raise Blocked("operator", f"editorial review failed: {exc}", provider_calls=self.calls,
                              cost=self.cost) from None
            self.cost += res.cost_usd
            problems = check_summary(res.data.get("work_summary"), briefing.rule_ids)
            if not problems:
                break
            ctx.log("work summary failed checks", attempt=attempt, problems=problems[:10])
            ask = (prompt + "\n\nYOUR PREVIOUS ANSWER'S work_summary FAILED THESE CHECKS; answer again in full "
                   "with them fixed:\n" + "\n".join(f"- {p}" for p in problems))
        if problems:
            raise Blocked("operator", "Agent 4's work summary failed its checks twice: " + "; ".join(problems)[:700],
                          provider_calls=self.calls, cost=self.cost)
        self.summary = normalize_summary(res.data["work_summary"], briefing.rule_ids)
        checks, defects, lesson = parse_review(res.data, rubric_for(rules))
        ctx.log("watched final cut", checks=checks, defects=len(defects), cost=res.cost_usd)
        return checks, defects, lesson

    def register(self, ctx: Context, d: EditorialDecision) -> Done:
        ctx.conn.execute(
            """INSERT INTO reviews (render_id, stage, decision, reviewer, reviewer_kind, format_id, beat_id, start_ms,
                                    end_ms, defect, evidence, next_owner, required_change, release_checks)
               VALUES (%s, %s, %s, %s, 'agent', %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)""",
            (d.render_id, d.stage, d.decision, ctx.worker_id, d.format_id.value if d.format_id else None,
             d.beat_id, None if d.start is None else int(round(d.start * 1000)),
             None if d.end is None else int(round(d.end * 1000)),
             d.defect, d.evidence, d.next_owner.value if d.next_owner else None, d.required_change,
             json.dumps(d.release_checks) if d.release_checks else None))
        spend = {"provider_calls": getattr(self, "calls", 0), "cost": getattr(self, "cost", 0.0),
                 "summary": getattr(self, "summary", None)}
        if d.decision != "pass":
            return Done(block=(d.next_owner.value, f"{d.decision}: {d.defect}"), **spend)
        if self.stage == "animatic":
            # The approved panel plan is the storyboard revision the animatic was built from.
            sb = ctx.conn.execute("SELECT storyboard_revision_id FROM renders WHERE id = %s",
                                  (d.render_id,)).fetchone()[0]
            return Done(revision_id=sb, next_stages=("render",), summary=spend["summary"])
        # Final pass: the episode now waits for the human editor's approval.
        return Done(render_id=d.render_id, **spend)
