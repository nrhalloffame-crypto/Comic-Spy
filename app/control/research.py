"""Operator and editor commands for live research (Agent 1).

start    operator: mark an eligible episode live and queue its research job
show     anyone: the current brief, readable, with what to check first-hand
confirm  editor: record a first-hand check of one claim (screen timestamp + comic page)
reject   editor: record that a claim does not hold up first-hand
After confirm/reject, the blocked research job is re-queued once every open claim has a decision.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.contracts.handoffs import ResearchBrief


class ResearchCommandError(RuntimeError):
    pass


def start_live(conn, episode_code: str) -> int:
    row = conn.execute("SELECT id FROM eligible_episodes WHERE episode_code = %s", (episode_code,)).fetchone()
    if row is None:
        raise ResearchCommandError(
            f"{episode_code} is not eligible (held, already started or unknown). A fixture trace marks CS-001 as "
            "started; reset the local stack first (scripts/research_live.sh --fresh).")
    has_jobs = conn.execute("SELECT count(*) FROM jobs WHERE episode_id = %s", (row[0],)).fetchone()[0]
    if has_jobs:
        raise ResearchCommandError(f"{episode_code} already has jobs; live and fixture work never share an episode")
    conn.execute("UPDATE episodes SET live = true WHERE id = %s", (row[0],))
    conn.execute("INSERT INTO audit_log (actor, action, entity, entity_id, detail) "
                 "VALUES (session_user, 'research.start_live', 'episode', %s, '{}'::jsonb)", (episode_code,))
    return conn.execute("SELECT enqueue_job('research', %s)", (row[0],)).fetchone()[0]


@dataclass
class CurrentBrief:
    episode_id: int
    revision_id: int
    revision: int
    status: str
    brief: ResearchBrief
    live: bool


def current_brief(conn, episode_code: str) -> CurrentBrief:
    row = conn.execute(
        """SELECT e.id, r.id, r.revision, r.handoff_status, r.content, e.live
           FROM episodes e JOIN document_revisions r ON r.id = e.current_brief_revision_id
           WHERE e.episode_code = %s""", (episode_code,)).fetchone()
    if row is None:
        raise ResearchCommandError(f"{episode_code} has no research brief yet")
    return CurrentBrief(row[0], row[1], row[2], row[3], ResearchBrief.model_validate(row[4]), row[5])


def format_brief(cb: CurrentBrief, decisions: dict[str, str]) -> str:
    b = cb.brief
    out = [f"{b.episode_code} · research brief revision {cb.revision} (id {cb.revision_id}) · {cb.status.upper()}"
           f"{'' if cb.live else ' · FIXTURE'}", ""]
    out.append(f"Supported comparison: {b.supported_comparison or '(none yet)'}")
    for c in b.claims:
        out += ["", f"[{c.claim_id}] {c.status.value.upper()} · {c.kind.value}", f"  Claim: {c.statement}"]
        if c.screen:
            loc = c.screen.timestamp_start or "no timestamp yet"
            if c.screen.timestamp_end:
                loc += f"–{c.screen.timestamp_end}"
            out += [f"  Screen: {c.screen.film} · {c.screen.release_or_cut} · {loc}",
                    f"          {c.screen.scene_locator or ''}".rstrip(),
                    f"          clip: {c.screen.source_url or '-'}"]
        if c.comic:
            issue = c.comic.issue.lstrip("#").strip()
            out += [f"  Comic:  {c.comic.title} #{issue} ({c.comic.continuity if isinstance(c.comic.continuity, str) else c.comic.continuity.value})"
                    f" · page {c.comic.page or '?'}{', panel ' + c.comic.panel if c.comic.panel else ''}",
                    f"          {c.comic.scene_locator or ''}".rstrip()]
        if c.screen_shows:
            out.append(f"  Screen shows: {c.screen_shows}")
        if c.comic_shows:
            out.append(f"  Comic shows:  {c.comic_shows}")
        if c.gap:
            out.append(f"  To check: {c.gap}")
        if c.status.value == "needs_research":
            from app.workers.research import comic_sources_check

            ok, why = comic_sources_check(c)
            out.append(f"  Comic from sources: {'eligible' if ok else 'not eligible'} ({why})")
        if c.claim_id in decisions:
            out.append(f"  Your decision so far: {decisions[c.claim_id]} (applied when the job reruns)")
        for f in c.findings:
            rel = "conflicts" if f.conflicts_with else "supports"
            out.append(f"    - {rel} · {f.source_type} · {f.url}\n      \"{f.excerpt}\"")
    if b.observations:
        out += ["", "Observations:"] + [f"  - {o}" for o in b.observations]
    if b.interpretations:
        out += ["", "Interpretations:"] + [f"  - {i}" for i in b.interpretations]
    if b.clearance_needs:
        out += ["", "Clearance needs:"] + [f"  - ({n.intended_use}) {n.description}" for n in b.clearance_needs]
    if b.failed_searches:
        out += ["", "Searches and ideas that came up empty:"] + [f"  - {s}" for s in b.failed_searches]
    if b.lesson_note:
        out += ["", f"Lesson: {b.lesson_note}"]
    return "\n".join(out)


def decisions_for(conn, cb: CurrentBrief) -> dict[str, str]:
    rows = conn.execute("SELECT claim_key, decision, confirmed_by FROM research_confirmations "
                        "WHERE brief_revision_id = %s ORDER BY id", (cb.revision_id,)).fetchall()
    return {k: f"{d} by {who}" for k, d, who in rows}


def record_decision(conn, episode_code: str, claim_key: str, decision: str, **fields) -> tuple[CurrentBrief, list[str]]:
    """Insert one confirmation/rejection for the current brief. Returns (brief, claims still open)."""
    cb = current_brief(conn, episode_code)
    if not cb.live:
        raise ResearchCommandError(f"{episode_code} is a fixture episode; there is nothing to confirm")
    claim = next((c for c in cb.brief.claims if c.claim_id == claim_key), None)
    if claim is None:
        raise ResearchCommandError(f"{claim_key} is not in {episode_code} revision {cb.revision} "
                                   f"(claims: {[c.claim_id for c in cb.brief.claims]})")
    if claim.status.value != "needs_research":
        raise ResearchCommandError(f"{claim_key} is already {claim.status.value}")
    if decision == "confirmed" and fields.get("comic_basis") == "sources":
        from app.workers.research import comic_sources_check

        ok, why = comic_sources_check(claim)
        if not ok:
            raise ResearchCommandError(f"{claim_key}: the comic side can't be verified from sources: {why}. "
                                       "Check the comic first-hand (--page, --comic-shows) or reject the claim.")
    cols = ["episode_id", "brief_revision_id", "claim_key", "decision", *fields.keys()]
    conn.execute(f"INSERT INTO research_confirmations ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))})",
                 (cb.episode_id, cb.revision_id, claim_key, decision, *fields.values()))
    decided = set(decisions_for(conn, cb))
    open_ = [c.claim_id for c in cb.brief.claims if c.status.value == "needs_research" and c.claim_id not in decided]
    return cb, open_


def rerun_research(conn, episode_code: str, actor: str) -> int:
    """Operator: research a live episode again from scratch (the old brief stays in its history)."""
    row = conn.execute("SELECT id, live FROM episodes WHERE episode_code = %s", (episode_code,)).fetchone()
    if row is None:
        raise ResearchCommandError(f"unknown episode {episode_code}")
    if not row[1]:
        raise ResearchCommandError(f"{episode_code} is a fixture episode")
    job = conn.execute("SELECT id, status FROM jobs WHERE episode_id = %s AND stage = 'research' "
                       "ORDER BY id DESC LIMIT 1", (row[0],)).fetchone()
    if job is None or job[1] not in ("blocked", "exhausted"):
        raise ResearchCommandError(f"{episode_code}'s research job must be blocked or exhausted to rerun "
                                   f"(it is {job[1] if job else 'missing'})")
    conn.execute("UPDATE episodes SET current_brief_revision_id = NULL WHERE id = %s", (row[0],))
    conn.execute("INSERT INTO audit_log (actor, action, entity, entity_id, detail) "
                 "VALUES (session_user, 'research.rerun', 'episode', %s, '{}'::jsonb)", (episode_code,))
    conn.execute("SELECT retry_job(%s, %s, 1)", (job[0], actor))
    return job[0]


def requeue_research(conn, cb: CurrentBrief, actor: str) -> int | None:
    row = conn.execute("SELECT id FROM jobs WHERE episode_id = %s AND stage = 'research' AND status = 'blocked' "
                       "ORDER BY id DESC LIMIT 1", (cb.episode_id,)).fetchone()
    if row is None:
        return None
    conn.execute("SELECT retry_job(%s, %s, 1)", (row[0], actor))
    return row[0]
