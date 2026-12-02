"""Agent 2 · Script and storyboard.

Input: the verified research-brief revision. Output: a storyboard/1 revision recording the
playbook version and format; the next stage is the animatic (Agent 3).

Fixture episodes get a labeled fixture storyboard. Live episodes:
1. Claude drafts the Short from the verified claims only, the Format Playbook sections that
   govern Agent 2, and the editor-approved Reference Library (moments + style guides).
2. Code builds the strict storyboard from the draft and checks it: verified claim IDs only,
   no quoted comic text, a speakable pace inside the format's time target, approved reference
   IDs only, labeled reconstructions on the evidence panels.
3. If checks fail, Claude gets one repair pass with the exact problems. If it still fails, the
   job blocks for the operator with the reasons; the spend is recorded either way.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from app.adapters.http import ProviderError
from app.adapters.models import ClaudeClient
from app.composition import COMPOSITION_RULES, SHOT_GUIDE
from app.contracts.common import FORMAT_TARGETS, FormatId, KristenPose
from app.contracts.handoffs import PANEL_PURPOSES, ResearchBrief, Storyboard
from app.contracts.references import MAX_QUOTE_WORDS
from app.knowledge.brief import build_briefing
from app.knowledge.report import check_summary, with_summary
from app.knowledge.report import normalize as normalize_summary
from app.workers import fixtures, packaging
from app.workers.base import Blocked, Context, Done, TransientError, register_revision

MAX_WORDS_PER_SECOND = 2.8   # speakable narration pace for a 25-second Short
RECON_LABEL = "Illustrated reconstruction"
KRISTEN = ("Kristen, Comic Spy's narrator: a white cat in round glasses and a brown trench coat, with natural "
           "four-legged cat proportions.")


@dataclass
class ScriptResult:
    storyboard: Storyboard
    provider_calls: int = 0
    cost: float = 0.0
    notes: dict[str, Any] = field(default_factory=dict)
    summary: dict | None = None   # Agent 2's checked work summary (live drafts only)


# ---------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------

def playbook_section(text: str, heading: str) -> str:
    m = re.search(rf"^##+ {re.escape(heading)}[^\n]*\n(.*?)(?=^## )", text, re.S | re.M)
    return m.group(1).strip() if m else ""


def playbook_guidance(text: str) -> str:
    parts = [f"## {h}\n{playbook_section(text, h)}" for h in
             ("Before writing", "Round 1 five-panel template", "Choose the format", "Agent 2 handoff")]
    formats = re.findall(r"^(## F0\d · [^\n]+\n.*?)(?=^## )", text, re.S | re.M)
    return "\n\n".join(parts + [f.strip() for f in formats])


def approved_references(conn) -> tuple[list[dict], list[dict]]:
    moments = conn.execute(
        """SELECT ref_id, start_ts, end_ts, format_ids, evidence_type, technique, cue, hold_timing, when_it_helps
           FROM reference_moments WHERE status = 'approved' ORDER BY ref_id""").fetchall()
    cols = ("ref_id", "start", "end", "formats", "evidence_type", "technique", "cue", "hold", "when")
    guides = conn.execute("SELECT DISTINCT ON (source_id) source_id, guide FROM reference_guides "
                          "ORDER BY source_id, id DESC").fetchall()
    return [dict(zip(cols, m)) for m in moments], [{"source_id": s, **(g.get("style_guide") or {})} for s, g in guides]


def verified_claims(brief: ResearchBrief) -> list[dict]:
    out = []
    for c in brief.claims:
        if c.status.value != "verified":
            continue
        out.append({
            "claim_id": c.claim_id, "kind": c.kind.value, "statement": c.statement,
            "screen": {"film": c.screen.film, "release": c.screen.release_or_cut,
                       "timestamp": f"{c.screen.timestamp_start}–{c.screen.timestamp_end or ''}".rstrip("–"),
                       "shows": c.screen_shows} if c.screen else None,
            "comic": {"issue": f"{c.comic.title} #{c.comic.issue.lstrip('#')}",
                      "continuity": c.comic.continuity if isinstance(c.comic.continuity, str) else c.comic.continuity.value,
                      "page": c.comic.page, "shows": c.comic_shows} if c.comic else None,
            "evidence": [{"type": f.source_type, "source": f.url, "excerpt": f.excerpt} for f in c.findings],
        })
    return out


# ---------------------------------------------------------------------------
# Draft schema (what Claude writes) and prompt
# ---------------------------------------------------------------------------

POSES = [p.value for p in KristenPose]
DRAFT_SCHEMA = {
    "type": "object",
    "properties": {
        "format_id": {"type": "string", "enum": [f.value for f in FormatId]},
        "format_reason": {"type": "string"},
        "target_duration": {"type": "number"},
        "hook": {"type": "string"},
        "payoff": {"type": "string"},
        "title_options": {"type": "array", "items": {"type": "string"}, "minItems": 1},
        "panels": {
            "type": "array", "minItems": 1,
            "items": {"type": "object", "properties": {
                "kristen_line": {"type": ["string", "null"]},
                "kristen_pose": {"type": "string", "enum": POSES + ["none"]},
                "claim_ids": {"type": "array", "items": {"type": "string"}},
                "source_labels": {"type": "array", "items": {"type": "string"}},
                "illustration_direction": {"type": "string"},
                "framing": {"type": "string"},
                "hold_seconds": {"type": "number"},
                "captions": {"type": "array", "items": {"type": "string"}},
                "transition": {"type": "string"}},
                "required": ["kristen_line", "kristen_pose", "claim_ids", "source_labels", "illustration_direction",
                             "framing", "hold_seconds", "captions", "transition"]}},
        "beats": {
            "type": "array", "minItems": 1,
            "items": {"type": "object", "properties": {
                "panel": {"type": "string", "enum": ["P1", "P2", "P3", "P4", "P5"]},
                "start": {"type": "number"}, "end": {"type": "number"},
                "voiceover": {"type": "string"},
                "claim_ids": {"type": "array", "items": {"type": "string"}},
                "evidence_locator": {"type": ["string", "null"]},
                "graphic_instructions": {"type": "string"},
                "layout": {"type": "string"},
                "captions": {"type": "array", "items": {"type": "string"}},
                "transition": {"type": ["string", "null"]}},
                "required": ["panel", "start", "end", "voiceover", "claim_ids", "evidence_locator",
                             "graphic_instructions", "layout", "captions", "transition"]}},
        "evidence": {
            "type": "array", "minItems": 1,
            "items": {"type": "object", "properties": {
                "claim_id": {"type": "string"}, "script_line": {"type": "string"},
                "kind": {"type": "string", "enum": ["observation", "interpretation"]}},
                "required": ["claim_id", "script_line", "kind"]}},
        "references_used": {
            "type": "array",
            "items": {"type": "object", "properties": {
                "reference_id": {"type": "string"}, "technique": {"type": "string"},
                "beat_number": {"type": "integer"}},
                "required": ["reference_id", "technique", "beat_number"]}},
    },
    "required": ["format_id", "format_reason", "target_duration", "hook", "payoff", "title_options", "panels",
                 "beats", "evidence", "references_used"],
}

SHOT_LINES = "\n".join(f"- {k.replace('_', ' ')}: {v}" for k, v in SHOT_GUIDE.items())

SYSTEM = f"""You are Agent 2, the script and storyboard writer for Comic Spy, a channel of short vertical videos \
that compare a superhero film moment with the comic it draws on. The narrator is {KRISTEN} Every Short is five \
illustrated panels in this order: P1 Kristen's question, P2 screen setup, P3 comic evidence, P4 comparison reveal, \
P5 character payoff.

Hard rules:
- Use ONLY the verified claims given. Every factual statement maps to a claim ID in `evidence`; anything else is \
labeled interpretation in the wording ("This makes Peter seem...").
- Never quote or reproduce the comic's dialogue, captions or sound effects, and never quote the film's dialogue. \
Write fresh narration in Kristen's voice.
- Don't claim what isn't in the claims: no page or panel numbers unless a claim gives them, no "first time" or \
"only" unless a claim says so, no filmmaker intent.
- Visuals are original illustrated reconstructions, never film frames or comic art. P2 and P3 show the labels \
"Screen · <film and release>" and "Comic · <issue>" and are visibly labeled as illustrated reconstructions.
- Pace: at most {MAX_WORDS_PER_SECOND} spoken words per second overall; stay inside the chosen format's time \
target. Beats are in order, don't overlap, and together cover the Short.
- Kristen appears (with a pose from the approved list) in P1 and P5; she can stay in voiceover elsewhere.
- Use one or two approved reference techniques where they solve a viewing problem (for example, a freeze and \
arrow on a split-second action). Cite them in references_used by their exact ID. Borrow the technique, never \
the words.
- Two accurate title options.
- Name the comic with its year when the narration introduces it, the way the film is introduced \
("In Amazing Fantasy #15, from 1962, ..."), using the cover date from the claims.
- Compose every panel with the shot guide below. Write each panel's `framing` as shot type, focal point and \
where the eye goes (for example "close-up on Peter's hand; eye drops to the web line"), not just "9:16".

{COMPOSITION_RULES}
Default shot per panel:
{SHOT_LINES}"""


def storyboard_summary(sb: Storyboard) -> str:
    lines = [f"Format {sb.format_id.value if sb.format_id else '-'}, {sb.target_duration:g}s. Titles: "
             f"{' | '.join(sb.editorial.title_options)}"]
    for p in sb.panels:
        lines.append(f"{p.panel_id} {p.purpose}: Kristen: {p.kristen_line or '-'} | art: {p.illustration_direction}")
    for b in sb.beats:
        lines.append(f"{b.beat_id} {b.panel_id} {b.short.start:g}-{b.short.end:g}s: {b.voiceover}")
    return "\n".join(lines)


def user_prompt(ep: dict, claims: list[dict], refs: list[dict], guides: list[dict], playbook: str,
                problems: list[str] | None = None, previous: dict | None = None,
                revising: tuple[Storyboard, list[dict]] | None = None) -> str:
    parts = [
        f"Episode {ep['code']} (slate #{ep['number']}), playlist: {ep['playlist']}.",
        f"Assigned topic (rewrite it if the claims don't support it): {ep['topic']}",
        "", "VERIFIED CLAIMS (the only facts you may use):", json.dumps(claims, indent=1, ensure_ascii=False),
        "", "APPROVED REFERENCE MOMENTS (techniques you may borrow):",
        "\n".join(f"- {r['ref_id']} [{', '.join(r['formats'])}; {r['evidence_type']}] {r['technique']} "
                  f"Cue: {r['cue']}. Hold: {r['hold']}. Helps when: {r['when']}" for r in refs) or "(none)",
        "", "STYLE NOTES FROM THE INSPIRATION SHORTS:",
        "\n".join(f"- {g['source_id']}: hook {g.get('hook_pattern', '')}; pace {g.get('narration_pace', '')}; "
                  f"borrow {'; '.join(g.get('borrow') or [])}; avoid {'; '.join(g.get('avoid') or [])}"
                  for g in guides) or "(none)",
        "", "FORMAT PLAYBOOK (Agent 2 sections):", playbook,
        "", "Write the draft: exactly five panels in order P1-P5, then the timed beats.",
    ]
    if revising:
        old, notes = revising
        parts += ["", f"THIS IS A REVISION of storyboard revision {old.revision}. The editor's notes come first: "
                  "address every one, keep what the notes don't ask to change, and still follow every rule.",
                  "EDITOR NOTES:", "\n".join(f"- ({n['by']}) {n['note']}" for n in notes),
                  "", "PREVIOUS STORYBOARD:", storyboard_summary(old)]
    if problems:
        parts += ["", "YOUR PREVIOUS DRAFT FAILED THESE CHECKS. Fix every one and return a complete new draft:",
                  "\n".join(f"- {p}" for p in problems),
                  "", "Previous draft:", json.dumps(previous, ensure_ascii=False)[:20000]]
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Build + check
# ---------------------------------------------------------------------------

def long_quotes(text: str) -> list[str]:
    return [q for q in re.findall(r"[\"“”]([^\"“”]+)[\"“”]", text or "") if len(q.split()) > MAX_QUOTE_WORDS]


def build_storyboard(draft: dict, *, ep: dict, brief: ResearchBrief, brief_revision_id: int, revision: int,
                     playbook_version: str, verified: set[str], approved_refs: set[str],
                     recent_titles: list[str] | None = None) -> tuple[Storyboard | None, list[str]]:
    problems: list[str] = []
    try:
        fmt = FormatId(draft.get("format_id"))
    except ValueError:
        return None, [f"format_id {draft.get('format_id')!r} is not F01-F05"]
    lo, hi = FORMAT_TARGETS[fmt]
    target = float(draft.get("target_duration") or 0)
    if not lo <= target <= hi:
        problems.append(f"target_duration {target:g}s is outside {fmt.value}'s {lo}-{hi}s target")

    panels_in = list(draft.get("panels") or [])
    if len(panels_in) != 5:
        problems.append(f"there must be exactly 5 panels (got {len(panels_in)})")
    beats_in = sorted(draft.get("beats") or [], key=lambda b: float(b.get("start", 0)))

    def bad_claims(ids, where):
        unknown = [c for c in ids if c not in verified]
        if unknown:
            problems.append(f"{where} cites {unknown}, which are not verified claims")
        return [c for c in ids if c in verified]

    panels = []
    for i, p in enumerate(panels_in[:5]):
        pid, purpose = f"P{i + 1}", PANEL_PURPOSES[i]
        pose = p.get("kristen_pose")
        pose = None if pose in (None, "none") else pose
        if pose and pose not in POSES:
            problems.append(f"{pid} pose {pose!r} is not an approved Kristen pose")
            pose = None
        if purpose in ("question", "character_payoff") and not (p.get("kristen_line") and pose):
            problems.append(f"{pid} needs Kristen's line and an approved pose")
        labels = list(p.get("source_labels") or [])
        if purpose == "screen_setup" and not any(lbl.lower().startswith("screen") for lbl in labels):
            problems.append("P2 must carry a 'Screen · …' source label")
        if purpose == "comic_evidence" and not any(lbl.lower().startswith("comic") for lbl in labels):
            problems.append("P3 must carry a 'Comic · …' source label")
        panels.append({
            "panel_id": pid, "purpose": purpose, "kristen_line": p.get("kristen_line") or None,
            "kristen_pose": pose or None, "source_labels": labels,
            "claim_ids": bad_claims(p.get("claim_ids") or [], pid),
            "illustration_direction": p.get("illustration_direction") or "", "framing": p.get("framing") or "9:16",
            "reconstruction_label": RECON_LABEL if purpose in ("screen_setup", "comic_evidence", "comparison_reveal")
            else None,
            "hold_seconds": max(0.0, float(p.get("hold_seconds") or 0)), "captions": list(p.get("captions") or []),
            "transition": p.get("transition") or "cut"})

    beats, words, end = [], 0, 0.0
    for n, b in enumerate(beats_in, start=1):
        bid = f"B{n:02d}"
        start, stop = float(b.get("start", 0)), float(b.get("end", 0))
        if stop <= start:
            problems.append(f"{bid} ends before it starts")
            stop = start + 0.5
        vo = b.get("voiceover") or ""
        words += len(vo.split())
        for q in long_quotes(vo) + [q for c in b.get("captions") or [] for q in long_quotes(c)]:
            problems.append(f"{bid} quotes {len(q.split())} words (\"{q[:40]}…\"); paraphrase instead")
        beats.append({
            "beat_id": bid, "panel_id": b.get("panel") or "P1", "short": {"start": start, "end": stop},
            "voiceover": vo, "claim_ids": bad_claims(b.get("claim_ids") or [], bid),
            "evidence_locator": b.get("evidence_locator") or None,
            "graphic_instructions": b.get("graphic_instructions") or "Original illustration per the panel direction",
            "layout": b.get("layout") or "full frame", "captions": list(b.get("captions") or []),
            "transition": b.get("transition") or None})
        end = max(end, stop)
    if beats and words / max(end, 1) > MAX_WORDS_PER_SECOND:
        problems.append(f"narration is {words} words in {end:g}s ({words / end:.1f}/s); keep it at or under "
                        f"{MAX_WORDS_PER_SECOND} words per second")
    for i, p in enumerate(panels):
        for line in [p["kristen_line"] or ""] + p["captions"]:
            for q in long_quotes(line):
                problems.append(f"{p['panel_id']} quotes {len(q.split())} words; paraphrase instead")
    for pid in ("P1", "P2", "P3", "P4", "P5"):
        if not any(b["panel_id"] == pid for b in beats):
            problems.append(f"no beat covers {pid}")

    evidence = []
    for e in draft.get("evidence") or []:
        if e.get("claim_id") not in verified:
            problems.append(f"evidence line cites {e.get('claim_id')!r}, which is not a verified claim")
            continue
        evidence.append({"claim_id": e["claim_id"], "script_line": e.get("script_line") or "",
                         "kind": e.get("kind") if e.get("kind") in ("observation", "interpretation") else "interpretation",
                         "source_ref": f"brief:{brief_revision_id}#{e['claim_id']}"})
    used = {c for p in panels for c in p["claim_ids"]} | {c for b in beats for c in b["claim_ids"]}
    for c in sorted(used - {e["claim_id"] for e in evidence}):
        problems.append(f"{c} is used without an evidence line")

    refs = []
    for r in draft.get("references_used") or []:
        rid, num = r.get("reference_id"), int(r.get("beat_number") or 0)
        if rid not in approved_refs:
            problems.append(f"reference {rid!r} is not an approved Reference Library moment")
        elif not 1 <= num <= len(beats):
            problems.append(f"reference {rid} points at beat {num}, which doesn't exist")
        else:
            refs.append({"reference_id": rid, "technique": r.get("technique") or "", "beat_id": f"B{num:02d}"})

    titles = [t.strip() for t in draft.get("title_options") or [] if t and t.strip()][:2]
    if len(titles) < 2:
        problems.append("give two title options")
    problems += packaging.title_problems(titles, ep.get("character"), recent_titles)
    if problems:
        return None, problems

    first = next(c for c in brief.claims if c.status.value == "verified")
    try:
        sb = Storyboard.model_validate({
            "episode_code": ep["code"], "slate_number": ep["number"], "revision": revision,
            "playlist": ep["playlist"],
            "screen_release": f"{first.screen.film} · {first.screen.release_or_cut}" if first.screen else ep["film"],
            "comic_issue": f"{first.comic.title} #{first.comic.issue.lstrip('#')}" if first.comic else "",
            "comic_continuity": str(first.comic.continuity.value if hasattr(first.comic.continuity, "value")
                                    else first.comic.continuity) if first.comic else "other",
            "format_id": fmt.value, "playbook_version": playbook_version, "target_duration": target,
            "brief_revision_id": brief_revision_id, "panels": panels, "beats": beats,
            "editorial": {"hook": draft.get("hook") or panels[0]["kristen_line"] or "",
                          "narration": " ".join(b["voiceover"] for b in beats),
                          "payoff": draft.get("payoff") or "", "title_options": titles},
            "evidence": evidence, "asset_notes": [], "references_used": refs, "status": "ready_for_production",
            "lesson_note": (draft.get("work_summary") or {}).get("lesson_proposed") or None})
    except ValidationError as exc:  # contract rules (overlaps, runtime, ...) come back as messages
        msgs = []
        for e in exc.errors():
            msg = str(e.get("msg", "")).removeprefix("Value error, ")
            msgs += [m.strip() for m in msg.split(";") if m.strip()]
        return None, msgs or [str(exc)[:600]]
    return sb, []


# ---------------------------------------------------------------------------
# Handler
# ---------------------------------------------------------------------------

class ScriptHandler:
    def produce(self, ctx: Context):
        row = ctx.conn.execute(
            """SELECT r.handoff_status, r.content, d.kind FROM document_revisions r
               JOIN documents d ON d.id = r.document_id WHERE r.id = %s""",
            (ctx.claim.input_revision_id,)).fetchone()
        revising = None
        if row[2] == "storyboard":   # an editor asked for a revision of this storyboard
            if not ctx.live:
                raise Blocked("operator", "storyboard revisions are for live episodes")
            old = Storyboard.model_validate(row[1])
            notes = [{"note": n, "by": by, "edits": ed} for n, by, ed in ctx.conn.execute(
                "SELECT note, requested_by, edits FROM storyboard_notes WHERE storyboard_revision_id = %s "
                "ORDER BY id", (ctx.claim.input_revision_id,)).fetchall()]
            if not notes:
                raise Blocked("editor", f"no revision notes on storyboard revision {old.revision}")
            if all(n["edits"] for n in notes):   # exact edits only: apply word for word, no model call
                return self._apply_edits(ctx, old, [e for n in notes for e in n["edits"]])
            revising = (old, notes)
            row = ctx.conn.execute("SELECT handoff_status, content, 'research_brief' FROM document_revisions "
                                   "WHERE id = %s", (old.brief_revision_id,)).fetchone()
            ctx.log("revising storyboard", revision=old.revision, notes=len(notes))
        if row[0] != "verified":
            raise Blocked("research", f"brief revision {ctx.claim.input_revision_id} is {row[0]}, not verified")
        code, number, publisher, character, topic, film = ctx.conn.execute(
            """SELECT e.episode_code, e.slate_number, e.publisher, e.character, e.topic, c.film
               FROM episodes e JOIN source_clips c ON c.id = e.source_clip_id WHERE e.id = %s""",
            (ctx.claim.episode_id,)).fetchone()
        version = fixtures.playbook_version(ctx.settings)
        ctx.log("read playbook", path=str(ctx.settings.playbook_path.name), version=version)
        if not ctx.live:
            sb = fixtures.storyboard(code, number, f"{publisher} · {character}", ctx.claim.input_revision_id, version)
            return ScriptResult(sb)
        ep = {"code": code, "number": number, "playlist": f"{publisher} · {character}", "topic": topic, "film": film,
              "character": character}
        brief_rev = revising[0].brief_revision_id if revising else ctx.claim.input_revision_id
        return self._draft_live(ctx, ep, ResearchBrief.model_validate(row[1]), version, brief_rev, revising)

    def _apply_edits(self, ctx: Context, old: Storyboard, edits: list[dict]) -> ScriptResult:
        from app.storyboard_edits import EditError, apply_edits

        revision = 1 + (ctx.conn.execute(
            """SELECT count(*) FROM document_revisions r JOIN documents d ON d.id = r.document_id
               WHERE d.episode_id = %s AND d.kind = 'storyboard'""", (ctx.claim.episode_id,)).fetchone()[0] or 0)
        try:
            content, counts = apply_edits(old.model_dump(mode="json"), edits)
            content["revision"] = revision
            sb = Storyboard.model_validate(content)
        except EditError as exc:
            raise Blocked("editor", f"exact edit failed: {exc}") from None
        except ValueError as exc:
            raise Blocked("editor", f"the edited storyboard fails its contract: {str(exc)[:600]}") from None
        words = sum(len(b.voiceover.split()) for b in sb.beats)
        end = max((b.short.end for b in sb.beats), default=1)
        if words / max(end, 1) > MAX_WORDS_PER_SECOND:
            raise Blocked("editor", f"after the edits the narration is {words} words in {end:g}s; keep it at or "
                                    f"under {MAX_WORDS_PER_SECOND} words per second")
        quoted = [q for b in sb.beats for q in long_quotes(b.voiceover)]
        if quoted:
            raise Blocked("editor", f"after the edits a line quotes {len(quoted[0].split())} words; paraphrase")
        ctx.log("applied exact edits", revision=revision, edits=len(edits), replacements=sum(counts))
        return ScriptResult(sb, 0, 0.0, {"exact_edits": len(edits)})

    def _draft_live(self, ctx: Context, ep: dict, brief: ResearchBrief, version: str, brief_rev: int,
                    revising=None) -> ScriptResult:
        s = ctx.settings
        key = s.anthropic_api_key.get_secret_value() if s.anthropic_api_key else ""
        try:
            model = ClaudeClient(key, s.anthropic_model, timeout=s.provider_timeout_seconds,
                                 usd_per_mtok_in=s.anthropic_usd_per_mtok_in,
                                 usd_per_mtok_out=s.anthropic_usd_per_mtok_out)
        except ProviderError as exc:
            raise Blocked("operator", str(exc)) from None
        claims = verified_claims(brief)
        if not claims:
            raise Blocked("research", "the brief has no verified claims to write from")
        refs, guides = approved_references(ctx.conn)
        playbook = playbook_guidance(s.playbook_path.read_text(encoding="utf-8"))
        brief_k = build_briefing(ctx.conn, s, "script", ctx.claim.episode_id, attempt_id=lambda: ctx.attempt_id,
                                 extra=" ".join(c["statement"] for c in claims)[:1500])
        ctx.log("briefed", search=brief_k.mode, rules=brief_k.rule_ids, context=[h.ref for h in brief_k.context],
                error=brief_k.error)
        recent = packaging.recent_titles(ctx.conn)
        system = "\n\n".join(x for x in (SYSTEM, packaging.script_text(), packaging.recent_titles_text(recent),
                                          brief_k.text()) if x)
        schema = with_summary(DRAFT_SCHEMA)
        revision = 1 + (ctx.conn.execute(
            """SELECT count(*) FROM document_revisions r JOIN documents d ON d.id = r.document_id
               WHERE d.episode_id = %s AND d.kind = 'storyboard'""", (ctx.claim.episode_id,)).fetchone()[0] or 0)
        verified = {c["claim_id"] for c in claims}
        approved = {r["ref_id"] for r in refs}

        calls, cost, problems, draft = 0, 0.0, None, None
        for attempt in (1, 2):
            if cost >= s.script_max_cost_usd:
                break
            try:
                res = model.structured(system=system, user=user_prompt(ep, claims, refs, guides, playbook, problems,
                                                                       draft, revising), schema=schema,
                                       max_tokens=s.research_max_output_tokens)
            except ProviderError as exc:
                calls, cost = calls + 1, cost + exc.cost
                if exc.kind == "transient":
                    raise TransientError(str(exc)) from None
                raise Blocked("operator", f"script drafting failed: {exc}"[:900], provider_calls=calls,
                              cost=cost) from None
            calls, cost, draft = calls + 1, cost + res.usage.cost_usd, res.data
            ctx.log("draft written", attempt=attempt, input_tokens=res.usage.input_tokens,
                    output_tokens=res.usage.output_tokens, est_cost_usd=res.usage.cost_usd)
            sb, problems = build_storyboard(draft, ep=ep, brief=brief, brief_revision_id=brief_rev,
                                            revision=revision, playbook_version=version, verified=verified,
                                            approved_refs=approved, recent_titles=recent)
            problems = (problems or []) + check_summary(draft.get("work_summary"), brief_k.rule_ids)
            if sb is not None and not problems:
                return ScriptResult(sb, calls, cost, {"attempts": attempt, "format_reason": draft.get("format_reason")},
                                    summary=normalize_summary(draft["work_summary"], brief_k.rule_ids))
            ctx.log("draft failed checks", attempt=attempt, problems=problems[:10])
        raise Blocked("operator", "the script draft failed its checks twice: " + "; ".join(problems or [])[:800],
                      provider_calls=calls, cost=cost)

    def register(self, ctx: Context, result) -> Done:
        sb = result.storyboard if isinstance(result, ScriptResult) else result
        calls = getattr(result, "provider_calls", 0)
        cost = getattr(result, "cost", 0.0)
        rev_id, _ = register_revision(ctx, "storyboard", sb.schema_version, sb.model_dump(mode="json"),
                                      sb.status.value, input_revision_id=ctx.claim.input_revision_id,
                                      playbook_version=sb.playbook_version,
                                      format_id=sb.format_id.value if sb.format_id else None)
        ctx.conn.execute("UPDATE episodes SET current_storyboard_revision_id = %s, format_id = %s WHERE id = %s",
                         (rev_id, sb.format_id.value if sb.format_id else None, ctx.claim.episode_id))
        if sb.status.value != "ready_for_production":
            return Done(revision_id=rev_id, block=(sb.blocker_owner.value, f"{sb.status.value}: {sb.blocker}"),
                        provider_calls=calls, cost=cost, summary=getattr(result, "summary", None))
        return Done(revision_id=rev_id, next_stages=("animatic",), provider_calls=calls, cost=cost,
                    summary=getattr(result, "summary", None))
