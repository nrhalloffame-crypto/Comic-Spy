"""Agent 1 · Research and fact-checking.

Input: the slate topic. Output: a research_brief/1 revision plus claim rows; the next stages are
script (Agent 2) and merchandising (Agent 6), as in the Playbook flow.

Fixture episodes get a labeled fixture brief. Live episodes run in two passes:

1. Research. The agent reads only the approved sites (Grand Comics Database, Wikipedia, Wikidata,
   Open Library, TVmaze) through their official APIs; Claude reads only that text and proposes
   claims with candidate locators. Every finding must quote its
   source word for word; quotes that are not in the fetched page are dropped. Claude can't watch
   the scene or open the comic, so every claim leaves this pass as needs_research and the job
   blocks for the editor, naming exactly what to check.
2. Confirmation. The editor watches the clip and checks the comic, then records each claim with
   `comic-spy research confirm` (or rejects it). Retrying the job merges those first-hand checks
   into a new revision without new provider calls. When no claim is left unresolved and at least
   one is confirmed, the brief is verified and Script and Merchandising are queued.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from app.adapters.approved_sources import APPROVED, ApprovedSources, approved_domain, gather_approved, source_type_for
from app.adapters.deep_research import SearchRun, WebSource
from app.adapters.http import ProviderError
from app.adapters.models import ClaudeClient
from app.contracts.handoffs import ResearchBrief
from app.knowledge.brief import build_briefing
from app.knowledge.report import check_summary, with_summary
from app.knowledge.report import normalize as normalize_summary
from app.workers import fixtures
from app.workers.base import Blocked, Context, Done, TransientError, register_revision

SOURCE_TYPES = ("firsthand_screen", "firsthand_comic", "publisher", "database", "secondary", "other")


@dataclass
class ResearchResult:
    brief: ResearchBrief
    provider_calls: int = 0
    cost: float = 0.0
    notes: dict[str, Any] = field(default_factory=dict)
    summary: dict | None = None   # Agent 1's checked work summary (live drafts only)


@dataclass(frozen=True)
class Lead:
    episode_code: str
    slate_number: int
    character: str
    publisher: str
    topic: str
    moment_to_verify: str
    comic_lead: str
    film: str
    clip_title: str
    clip_url: str


def load_lead(conn, episode_id: int) -> Lead:
    row = conn.execute(
        """SELECT e.episode_code, e.slate_number, e.character, e.publisher, e.topic, e.moment_to_verify,
                  e.comic_lead, c.film, c.title, c.url
           FROM episodes e JOIN source_clips c ON c.id = e.source_clip_id WHERE e.id = %s""",
        (episode_id,)).fetchone()
    return Lead(*row)


# ---------------------------------------------------------------------------
# Pass 1: web research
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """You are Agent 1, the research and fact-checking agent for Comic Spy, a YouTube Shorts \
channel that compares a superhero film moment with the comic it draws on. Your brief goes to the \
script writer, so accuracy beats completeness.

Rules:
- The sources come only from Comic Spy's approved sites: the Grand Comics Database (indexed from \
actual copies), Wikipedia, Wikidata, Open Library and TVmaze.
- Use ONLY the numbered sources provided. Do not use outside knowledge to fill gaps; if a fact \
is not in the sources, say it is missing.
- Every finding must quote its source WORD FOR WORD (a short excerpt, under 300 characters, copied \
exactly). Findings whose quote is not in the source are discarded automatically.
- Never invent a timestamp, page or panel number. Give a timestamp or page only if a source states \
it; otherwise describe a reproducible scene locator (what happens just before and after) and leave \
the number empty.
- You cannot watch the film clip or see the comic pages. A person will check each claim first-hand, \
so write `gap` as precise instructions for that check: what to look for, where (the linked clip, \
the comic issue), and what would confirm or refute it.
- Separate observations (what is shown) from interpretations. Label thematic parallels as \
interpretation or thematic_parallel, never as observation.
- Name the specific release or cut for the screen side when sources identify it; otherwise say \
which release must be identified.
- Prefer firsthand and publisher or database sources over fan commentary; keep conflicting evidence \
as findings marked as conflicts.
- If the sources do not support the proposed comparison, say so in supported_comparison and \
propose the narrower comparison they do support. A plausible but unsupported idea goes in \
unsupported_ideas, not in claims.
- Production will use original illustrated reconstructions. List clearance needs for any source \
media someone might want to show (film frames, comic panels).
- Never reproduce the comic's own dialogue, captions or sound effects, even when a source quotes \
them: describe what happens in your own words. Your source excerpts quote the summary or article, \
not the comic's text.
- A comic claim is verified from at least two of these sites agreeing, at least one of them the Grand \
Comics Database, Wikidata or Open Library, so quote every site that supports a claim.
- Be concise: 1 to 3 claims, at most 4 findings per claim, one or two sentences per field. The \
brief is a checklist for a person, not an essay."""

LOCATOR_SCREEN = {
    "type": "object",
    "properties": {
        "release_or_cut": {"type": "string", "description": "Specific release or cut, or what must be identified"},
        "timestamp_start": {"type": ["string", "null"], "description": "Only if a source states it"},
        "timestamp_end": {"type": ["string", "null"]},
        "scene_locator": {"type": "string", "description": "Reproducible description of where the moment is"},
    },
    "required": ["release_or_cut", "scene_locator"],
}
LOCATOR_COMIC = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "issue": {"type": "string"},
        "continuity": {"type": "string", "description": "Earth-616, Mirage, IDW or other"},
        "page": {"type": ["string", "null"], "description": "Only if a source states it"},
        "panel": {"type": ["string", "null"]},
        "scene_locator": {"type": "string", "description": "Reproducible description of the comic moment"},
    },
    "required": ["title", "issue", "continuity", "scene_locator"],
}
BRIEF_SCHEMA = {
    "type": "object",
    "properties": {
        "claims": {
            "type": "array", "minItems": 1, "maxItems": 3,
            "items": {
                "type": "object",
                "properties": {
                    "statement": {"type": "string"},
                    "kind": {"type": "string", "enum": ["observation", "interpretation", "thematic_parallel"]},
                    "screen": LOCATOR_SCREEN,
                    "comic": LOCATOR_COMIC,
                    "screen_shows": {"type": "string", "description": "What the screen moment shows, per the sources"},
                    "comic_shows": {"type": "string", "description": "What the comic moment shows, per the sources"},
                    "findings": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "source_id": {"type": "string", "description": "S1, S2, ..."},
                                "excerpt": {"type": "string", "description": "Exact quote from that source"},
                                "source_type": {"type": "string", "enum": list(SOURCE_TYPES)},
                                "relation": {"type": "string", "enum": ["supports", "conflicts"]},
                            },
                            "required": ["source_id", "excerpt", "source_type", "relation"],
                        },
                    },
                    "gap": {"type": "string", "description": "What the editor must check first-hand, precisely"},
                },
                "required": ["statement", "kind", "screen", "comic", "screen_shows", "comic_shows", "findings", "gap"],
            },
        },
        "supported_comparison": {"type": "string"},
        "observations": {"type": "array", "items": {"type": "string"}},
        "interpretations": {"type": "array", "items": {"type": "string"}},
        "unsupported_ideas": {"type": "array", "items": {"type": "string"}},
        "clearance_needs": {
            "type": "array",
            "items": {"type": "object", "properties": {
                "description": {"type": "string"},
                "intended_use": {"type": "string", "enum": ["production", "release"]},
                "note": {"type": "string"}},
                "required": ["description", "intended_use"]},
        },
    },
    "required": ["claims", "supported_comparison", "observations", "interpretations"],
}


def user_prompt(lead: Lead, sources: list[WebSource]) -> str:
    parts = [
        f"Episode {lead.episode_code} (slate #{lead.slate_number}), {lead.publisher}, character: {lead.character}.",
        f"Topic: {lead.topic}",
        f"Screen moment to verify: {lead.moment_to_verify}",
        f"Film: {lead.film}. Linked clip: \"{lead.clip_title}\" {lead.clip_url}",
        f"Proposed comic anchor: {lead.comic_lead}",
        "",
        "Web sources (the only evidence you may use):",
    ]
    for s in sources:
        parts += [f"\n=== {s.source_id} · {s.title} · {s.url}", f"Search: {s.query}",
                  f"Summary: {s.description}" if s.description else "", s.text or "(no page text)"]
    parts.append("\nFill in the research brief.")
    return "\n".join(p for p in parts if p is not None)


def _norm(text: str) -> str:
    text = re.sub(r"[‘’]", "'", text)
    text = re.sub(r"[“”]", '"', text)
    text = re.sub(r"[*_`>#\[\]]", "", text)
    return re.sub(r"\s+", " ", text).strip().lower()


def quote_in_source(excerpt: str, source: WebSource) -> bool:
    q = _norm(excerpt)
    return len(q) >= 12 and q in _norm(f"{source.title} {source.description} {source.text}")


def build_live_brief(lead: Lead, draft: dict, run: SearchRun) -> tuple[ResearchBrief, dict]:
    """Turn Claude's draft into a contract brief: quotes checked, every claim needs_research."""
    by_id = {s.source_id: s for s in run.sources}
    dropped: list[str] = []
    claims = []
    for i, c in enumerate(draft.get("claims") or [], start=1):
        findings = []
        for f in c.get("findings") or []:
            src = by_id.get(str(f.get("source_id", "")).strip())
            excerpt = str(f.get("excerpt") or "").strip()
            if not src or not quote_in_source(excerpt, src):
                dropped.append(f"C{i:02d}:{f.get('source_id')}")
                continue
            claim_id = f"{lead.episode_code}-C{i:02d}"
            st = source_type_for(src.url)
            if st is None:  # not an approved site: never used as evidence
                dropped.append(f"C{i:02d}:{f.get('source_id')}")
                continue
            findings.append({"url": src.url, "source_type": st, "excerpt": excerpt[:500],
                             **({"conflicts_with": [claim_id]} if f.get("relation") == "conflicts"
                                else {"supports_claim": claim_id})})
        screen, comic = c.get("screen") or {}, c.get("comic") or {}
        screen_loc = {"film": lead.film, "release_or_cut": screen.get("release_or_cut") or "release not identified",
                      "source_url": lead.clip_url, "timestamp_start": screen.get("timestamp_start") or None,
                      "timestamp_end": screen.get("timestamp_end") or None,
                      "scene_locator": screen.get("scene_locator") or None}
        comic_loc = {"title": comic.get("title") or lead.comic_lead, "issue": comic.get("issue") or "unknown",
                     "continuity": comic.get("continuity") or "other", "page": comic.get("page") or None,
                     "panel": comic.get("panel") or None, "scene_locator": comic.get("scene_locator") or None}
        gap = (c.get("gap") or "").strip() or "Editor must confirm both locators first-hand."
        if not findings:
            gap = "No quoted source supports this claim. " + gap
        claims.append({
            "claim_id": f"{lead.episode_code}-C{i:02d}", "statement": c.get("statement", "").strip(),
            "kind": c.get("kind") if c.get("kind") in ("observation", "interpretation", "thematic_parallel")
            else "interpretation",
            "status": "needs_research",
            "screen": screen_loc if (screen_loc["timestamp_start"] or screen_loc["scene_locator"]) else None,
            "comic": comic_loc if (comic_loc["page"] or comic_loc["scene_locator"]) else None,
            "screen_shows": c.get("screen_shows"), "comic_shows": c.get("comic_shows"),
            "gap": f"First-hand check needed: {gap}"[:2000], "findings": findings,
        })
    failed = [f"lookup failed: {q}" for q in run.failed_queries] + [f"nothing found: {q}" for q in run.empty_queries]
    failed += [f"no idea supported: {u}" for u in draft.get("unsupported_ideas") or []]
    brief = ResearchBrief.model_validate({
        "episode_code": lead.episode_code, "slate_number": lead.slate_number, "character": lead.character,
        "status": "needs_research", "claims": claims,
        "supported_comparison": draft.get("supported_comparison"),
        "observations": draft.get("observations") or [], "interpretations": draft.get("interpretations") or [],
        "clearance_needs": [n for n in draft.get("clearance_needs") or [] if n.get("description")],
        "failed_searches": failed, "lesson_note": draft.get("lesson_note"),
    })
    return brief, {"dropped_unquoted_findings": dropped, "sources": len(run.sources)}


def research_live(ctx: Context, lead: Lead) -> ResearchResult:
    s = ctx.settings
    key = lambda v: v.get_secret_value() if v else ""  # noqa: E731
    try:
        model = ClaudeClient(key(s.anthropic_api_key), s.anthropic_model, timeout=s.provider_timeout_seconds,
                             usd_per_mtok_in=s.anthropic_usd_per_mtok_in,
                             usd_per_mtok_out=s.anthropic_usd_per_mtok_out)
    except ProviderError as exc:
        raise Blocked("operator", str(exc)) from None
    sites = ApprovedSources(contact=s.research_contact, timeout=min(s.provider_timeout_seconds, 60),
                            max_chars=s.research_source_chars,
                            gcd_auth=(s.gcd_email, key(s.gcd_password)) if s.gcd_email and s.gcd_password else None)
    try:
        run = gather_approved(sites, film=lead.film, clip_title=lead.clip_title, comic_lead=lead.comic_lead,
                              character=lead.character)
    except ProviderError as exc:
        _raise_provider(exc, calls=0, cost=0.0)
    ctx.log("approved sources read", lookups=run.calls, sources=len(run.sources),
            empty=len(run.empty_queries), failed=len(run.failed_queries))
    if not run.sources:
        if run.failed_queries and not run.empty_queries:
            raise TransientError(f"every approved-source lookup failed: {run.failed_queries}")
        raise Blocked("research", f"the approved sites have nothing on {lead.episode_code} ({lead.comic_lead}; "
                      f"{lead.film})", provider_calls=run.calls)

    # Keep the prompt inside the per-brief spend cap (about 4 characters per token, plus output).
    sources = list(run.sources)
    max_out = s.research_max_output_tokens
    budget_in_tokens = (s.research_max_cost_usd * 1_000_000 - max_out * s.anthropic_usd_per_mtok_out) \
        / max(s.anthropic_usd_per_mtok_in, 1e-9)
    prompt = user_prompt(lead, sources)
    while len(prompt) / 4 > budget_in_tokens and len(sources) > 1:
        sources.pop()
        prompt = user_prompt(lead, sources)
    if len(prompt) / 4 > budget_in_tokens:
        raise Blocked("operator", f"research prompt exceeds RESEARCH_MAX_COST_USD={s.research_max_cost_usd}",
                      provider_calls=run.calls)

    briefing = build_briefing(ctx.conn, s, "research", ctx.claim.episode_id, attempt_id=lambda: ctx.attempt_id,
                              extra=f"{lead.comic_lead} {lead.clip_title} {lead.character}")
    ctx.log("briefed", search=briefing.mode, rules=briefing.rule_ids, context=[h.ref for h in briefing.context],
            error=briefing.error)
    system, schema = f"{SYSTEM_PROMPT}\n\n{briefing.text()}", with_summary(BRIEF_SCHEMA)
    calls, cost, ask, problems = run.calls, 0.0, prompt, []
    for attempt in (1, 2):
        try:
            result = model.structured(system=system, user=ask, schema=schema, max_tokens=max_out)
        except ProviderError as exc:
            _raise_provider(exc, calls=calls + 1, cost=cost + exc.cost)
        calls, cost = calls + 1, cost + result.usage.cost_usd
        ctx.log("model finished", model=result.model, input_tokens=result.usage.input_tokens,
                output_tokens=result.usage.output_tokens, est_cost_usd=result.usage.cost_usd, attempt=attempt)
        problems = check_summary(result.data.get("work_summary"), briefing.rule_ids)
        if not problems:
            break
        ctx.log("work summary failed checks", attempt=attempt, problems=problems[:10])
        if cost >= s.research_max_cost_usd:
            break
        ask = (f"{prompt}\n\nYOUR PREVIOUS ANSWER'S work_summary FAILED THESE CHECKS. Return the complete answer "
               "again with every problem fixed:\n" + "\n".join(f"- {p}" for p in problems))
    if problems:
        raise Blocked("operator", "research work summary failed its checks twice: " + "; ".join(problems)[:800],
                      provider_calls=calls, cost=cost)
    summary = normalize_summary(result.data["work_summary"], briefing.rule_ids)
    result.data["lesson_note"] = summary["lesson_proposed"]
    try:
        brief, notes = build_live_brief(lead, result.data, run)
    except Exception as exc:  # the draft didn't fit the contract: keep the spend, route to research
        raise Blocked("research", f"model draft did not fit research_brief/1: {exc}"[:900],
                      provider_calls=calls, cost=cost) from None
    notes.update(model=result.model, input_tokens=result.usage.input_tokens,
                 output_tokens=result.usage.output_tokens, sources_used=len(sources))
    ctx.log("brief drafted", claims=len(brief.claims), **{k: v for k, v in notes.items() if k != "model"})
    return ResearchResult(brief, provider_calls=calls, cost=cost, notes=notes, summary=summary)


def _raise_provider(exc: ProviderError, *, calls: int, cost: float):
    if exc.kind == "transient":
        raise TransientError(str(exc)) from None
    if exc.kind == "quota":
        raise Blocked("operator", f"{exc.provider} credit is used up ({exc.detail}); top up or wait for the "
                      "monthly refresh, then retry this job", provider_calls=calls, cost=cost) from None
    if exc.kind == "auth":
        raise Blocked("operator", f"{exc.provider} key was rejected; fix it in .env and retry",
                      provider_calls=calls, cost=cost) from None
    raise Blocked("operator", str(exc)[:900], provider_calls=calls, cost=cost) from None


# ---------------------------------------------------------------------------
# Pass 2: merge the editor's first-hand confirmations
# ---------------------------------------------------------------------------

STRONG_SOURCE_TYPES = ("database",)


def comic_sources_check(claim) -> tuple[bool, str]:
    """Comic side verified from sources: at least two quoted, supporting findings from different
    websites, at least one of them a publisher page or comic database (decision 0001)."""
    findings = claim["findings"] if isinstance(claim, dict) else [f.model_dump(mode="json") for f in claim.findings]
    support = [f for f in findings if f.get("supports_claim") and approved_domain(str(f.get("url", "")))]
    domains = {approved_domain(f["url"]) for f in support}
    strong = {d for d in domains if APPROVED[d][1] in STRONG_SOURCE_TYPES}
    if len(domains) < 2:
        return False, (f"needs supporting quotes from at least 2 approved sites (has {len(domains)}"
                       f"{': ' + ', '.join(sorted(APPROVED[d][0] for d in domains)) if domains else ''})")
    if not strong:
        return False, "needs at least one supporting quote from the Grand Comics Database, Wikidata or Open Library"
    names = ", ".join(sorted(APPROVED[d][0] for d in domains))
    return True, f"{len(support)} quoted findings from {len(domains)} approved sites ({names})"


def merge_confirmations(brief: ResearchBrief, confirmations: list[dict], lead: Lead) -> ResearchBrief | None:
    """New brief with confirmed/rejected claims applied, or None if nothing new was confirmed."""
    latest = {}
    for c in confirmations:  # ordered by id; the latest decision per claim wins
        latest[c["claim_key"]] = c
    if not latest:
        return None
    data = brief.model_dump(mode="json")
    changed = False
    for claim in data["claims"]:
        conf = latest.get(claim["claim_id"])
        if not conf or claim["status"] != "needs_research":
            continue
        changed = True
        who = conf["confirmed_by"]
        if conf["decision"] == "rejected":
            claim["status"] = "unsupported"
            claim["gap"] = f"Rejected by {who} on first-hand check: {conf['note']}"
            continue
        clip_url = lead.clip_url
        screen = claim.get("screen") or {"film": lead.film, "source_url": clip_url}
        screen.update(release_or_cut=conf["screen_release"], timestamp_start=conf["screen_start"],
                      timestamp_end=conf["screen_end"], source_url=screen.get("source_url") or clip_url)
        comic = claim.get("comic") or {"title": lead.comic_lead, "issue": "unknown", "continuity": "other"}
        from_sources = conf.get("comic_basis") == "sources"
        if from_sources:
            ok, why = comic_sources_check(claim)
            if not ok:  # the rule wasn't met: keep the claim open and say why
                claim["gap"] = (f"{who} confirmed the screen side, but the comic side can't be verified from "
                                f"sources: {why}. Check the comic first-hand or reject the claim.")[:2000]
                continue
            if not comic.get("page") and not comic.get("scene_locator"):
                claim["gap"] = "The comic side has no scene locator to verify from sources."
                continue
        else:
            comic.update(page=conf["comic_page"], panel=conf["comic_panel"])
        claim.update(status="verified", screen=screen, comic=comic, gap=None, screen_shows=conf["screen_shows"],
                     comic_shows=conf.get("comic_shows") or claim.get("comic_shows"))
        note = f" Note: {conf['note']}" if conf.get("note") else ""
        claim["findings"] = list(claim.get("findings") or []) + [
            {"url": screen.get("source_url") or clip_url, "source_type": "firsthand_screen",
             "excerpt": f"Checked by {who} at {conf['screen_start']}: {conf['screen_shows']}{note}"[:500],
             "supports_claim": claim["claim_id"]}]
        if not from_sources:
            claim["findings"].append(
                {"url": f"comic:{comic.get('title')} {comic.get('issue')} p.{conf['comic_page']}",
                 "source_type": "firsthand_comic",
                 "excerpt": f"Checked by {who}, page {conf['comic_page']}"
                            f"{', panel ' + conf['comic_panel'] if conf.get('comic_panel') else ''}: "
                            f"{conf['comic_shows']}"[:500],
                 "supports_claim": claim["claim_id"]})
    if not changed:
        return None
    statuses = [c["status"] for c in data["claims"]]
    data["status"] = "verified" if "verified" in statuses and "needs_research" not in statuses else "needs_research"
    return ResearchBrief.model_validate(data)


def pending_confirmations(conn, episode_id: int, brief_revision_id: int) -> list[dict]:
    rows = conn.execute(
        """SELECT claim_key, decision, screen_release, screen_start, screen_end, screen_shows, comic_page,
                  comic_panel, comic_shows, note, confirmed_by, comic_basis
           FROM research_confirmations WHERE episode_id = %s AND brief_revision_id = %s ORDER BY id""",
        (episode_id, brief_revision_id)).fetchall()
    cols = ("claim_key", "decision", "screen_release", "screen_start", "screen_end", "screen_shows", "comic_page",
            "comic_panel", "comic_shows", "note", "confirmed_by", "comic_basis")
    return [dict(zip(cols, r)) for r in rows]


def needs_research_detail(brief: ResearchBrief) -> str:
    open_ = [c.claim_id for c in brief.claims if c.status.value == "needs_research"]
    return (f"needs_research: confirm or reject {open_} first-hand "
            f"(comic-spy research show {brief.episode_code}), then retry this job")


# ---------------------------------------------------------------------------
# Handler
# ---------------------------------------------------------------------------

class ResearchHandler:
    def produce(self, ctx: Context) -> ResearchResult:
        lead = load_lead(ctx.conn, ctx.claim.episode_id)
        if not ctx.live:
            brief = fixtures.research_brief(lead.episode_code, lead.slate_number, lead.character, lead.film,
                                            lead.clip_url, lead.comic_lead)
            ctx.log("fixture brief prepared", claims=len(brief.claims))
            return ResearchResult(brief)

        current = ctx.conn.execute(
            """SELECT r.id, r.content, r.handoff_status FROM episodes e
               JOIN document_revisions r ON r.id = e.current_brief_revision_id WHERE e.id = %s""",
            (ctx.claim.episode_id,)).fetchone()
        if current and current[2] == "needs_research":
            brief = ResearchBrief.model_validate(current[1])
            merged = merge_confirmations(brief, pending_confirmations(ctx.conn, ctx.claim.episode_id, current[0]), lead)
            if merged is None:
                raise Blocked("editor", "no new confirmations recorded. " + needs_research_detail(brief))
            ctx.log("merged editor confirmations", status=merged.status, from_revision=current[0])
            return ResearchResult(merged, notes={"merged_from_revision": current[0]})
        if current and current[2] == "verified":
            raise Blocked("operator", f"{lead.episode_code} already has a verified brief (revision {current[0]})")
        return research_live(ctx, lead)

    def register(self, ctx: Context, result: ResearchResult) -> Done:
        brief = result.brief
        content = brief.model_dump(mode="json")
        rev_id, _ = register_revision(ctx, "research_brief", brief.schema_version, content, brief.status,
                                      input_revision_id=result.notes.get("merged_from_revision"))
        for c in brief.claims:
            evidence = [f.model_dump(mode="json") for f in c.findings]
            ctx.conn.execute(
                """INSERT INTO claims (episode_id, brief_revision_id, claim_key, statement, claim_kind,
                                       verification_status, screen_title, screen_release, screen_locator,
                                       comic_title, comic_issue, comic_continuity, comic_locator, evidence, gap)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s)""",
                (ctx.claim.episode_id, rev_id, c.claim_id, c.statement, c.kind.value, c.status.value,
                 c.screen.film if c.screen else None, c.screen.release_or_cut if c.screen else None,
                 (c.screen.timestamp_start or c.screen.scene_locator) if c.screen else None,
                 c.comic.title if c.comic else None, c.comic.issue if c.comic else None,
                 str(c.comic.continuity.value if hasattr(c.comic.continuity, "value") else c.comic.continuity)
                 if c.comic else None,
                 (c.comic.page or c.comic.scene_locator) if c.comic else None,
                 json.dumps(evidence), c.gap))
        ctx.conn.execute("UPDATE episodes SET current_brief_revision_id = %s WHERE id = %s",
                         (rev_id, ctx.claim.episode_id))
        calls, cost = result.provider_calls, result.cost
        if brief.status != "verified":
            owner = "editor" if ctx.live else "research"
            detail = needs_research_detail(brief) if ctx.live else \
                f"needs_research: unresolved claims {[c.claim_id for c in brief.claims if c.status.value != 'verified']}"
            return Done(revision_id=rev_id, block=(owner, detail), provider_calls=calls, cost=cost,
                        summary=result.summary)
        return Done(revision_id=rev_id, next_stages=("script", "merchandising"), provider_calls=calls, cost=cost,
                    summary=result.summary)
