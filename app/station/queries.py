"""What the station shows: read-only queries over the control plane. Every function takes an open connection."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from app.station.catalog import (
    AGENTS,
    BY_NUM,
    OWNER_WORDS,
    STAGE_LABELS,
    agent_status,
    step_state,
)

PANELS = ("P1", "P2", "P3", "P4", "P5")


class NotFound(LookupError):
    pass


def _rows(cur) -> list[dict]:
    cols = [d.name for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def _one(cur) -> dict | None:
    cols = [d.name for d in cur.description]
    r = cur.fetchone()
    return dict(zip(cols, r)) if r else None


def _json(v) -> Any:
    return json.loads(v) if isinstance(v, str) else v


def _money(v) -> float:
    return round(float(v or 0), 4)


# --- episodes ----------------------------------------------------------------------------------------------

def episode(conn, code: str) -> dict:
    row = _one(conn.execute(
        """SELECT e.id, e.episode_code AS code, e.publisher, e.character, e.topic, e.moment_to_verify, e.comic_lead,
                  e.status, e.live, c.film, c.title AS clip_title, c.url AS clip_url,
                  e.current_brief_revision_id, e.current_storyboard_revision_id
           FROM episodes e LEFT JOIN source_clips c ON c.id = e.source_clip_id WHERE e.episode_code = %s""", (code,)))
    if row is None:
        raise NotFound(f"{code} is not on the slate")
    return row


def episodes(conn) -> list[dict]:
    """Shorts that have started (anything beyond 'slated' or with jobs), in slate order."""
    rows = _rows(conn.execute(
        """SELECT e.episode_code AS code, e.character, e.topic, e.status, e.live, c.film,
                  (SELECT j.stage FROM jobs j WHERE j.episode_id = e.id ORDER BY j.created_at DESC LIMIT 1) AS stage,
                  (SELECT count(*) FROM jobs j WHERE j.episode_id = e.id AND j.status IN ('blocked', 'exhausted'))
                      AS blocked
           FROM episodes e LEFT JOIN source_clips c ON c.id = e.source_clip_id
           WHERE e.status <> 'slated' OR EXISTS (SELECT 1 FROM jobs j WHERE j.episode_id = e.id)
           ORDER BY e.slate_number"""))
    for r in rows:
        r["stage_label"] = STAGE_LABELS.get(r["stage"], "Not started")
    return rows


def next_topics(conn, query: str = "", limit: int = 25) -> list[dict]:
    """Slate topics that can start now (not held, not started), for New project."""
    q = query.strip()
    like = f"%{q}%"
    return _rows(conn.execute(
        """SELECT e.episode_code AS code, e.publisher, e.character, e.topic, e.moment_to_verify, e.comic_lead,
                  c.film, c.title AS clip_title, e.queue_position
           FROM eligible_episodes e LEFT JOIN source_clips c ON c.id = e.source_clip_id
           WHERE NOT EXISTS (SELECT 1 FROM jobs j WHERE j.episode_id = e.id)
             AND (%s = '' OR e.character ILIKE %s OR e.topic ILIKE %s OR c.film ILIKE %s OR e.episode_code ILIKE %s)
           ORDER BY e.queue_position LIMIT %s""", (q, like, like, like, like, limit)))


# --- spend ---------------------------------------------------------------------------------------------------

def _sum(conn, sql: str, args=()) -> float:
    try:
        with conn.transaction():
            return _money(conn.execute(sql, args).fetchone()[0])
    except Exception:   # a table from a later migration may be missing on an older database
        return 0.0


def spend(conn, settings) -> list[dict]:
    """What Comic Spy has recorded spending, by service, against its own limits (estimates from list prices)."""
    attempts = "SELECT coalesce(sum(a.est_cost_usd), 0) FROM job_attempts a JOIN jobs j ON j.id = a.job_id " \
               "WHERE j.stage = ANY(%s)"
    return [
        {"key": "claude", "name": "Claude + Firecrawl · Agents 1–2", "account": "Anthropic / Firecrawl",
         "spent": _sum(conn, attempts, (["research", "script"],)), "limit": None,
         "note": f"capped per run at ${settings.research_max_cost_usd:g} (research), "
                 f"${settings.script_max_cost_usd:g} (script)"},
        {"key": "chat", "name": "Claude chat", "account": "Anthropic",
         "spent": _sum(conn, "SELECT coalesce(sum(est_cost_usd), 0) FROM station_chat_messages"), "limit": None,
         "note": "each message shows its cost"},
        {"key": "review", "name": "Gemini review · Agent 4", "account": "Google Cloud",
         "spent": _sum(conn, attempts, (["editorial_animatic", "editorial_final"],)), "limit": None, "note": ""},
        {"key": "images", "name": "Panel images · Agent 3", "account": "Google Cloud",
         "spent": _sum(conn, "SELECT (SELECT coalesce(sum(est_cost_usd), 0) FROM panel_images) + "
                             "(SELECT coalesce(sum(est_cost_usd), 0) FROM panel_depths)"),
         "limit": settings.image_spend_limit_usd, "note": "IMAGE_SPEND_LIMIT_USD"},
        {"key": "voice", "name": "Kristen's voice · Agent 3", "account": "Google Cloud",
         "spent": _sum(conn, "SELECT coalesce(sum(est_cost_usd), 0) FROM tts_requests"),
         "limit": settings.voice_spend_limit_usd, "note": "VOICE_SPEND_LIMIT_USD"},
        {"key": "veo", "name": "Veo clips · Agent 3", "account": "Google Cloud",
         "spent": _sum(conn, "SELECT coalesce(sum(est_cost_usd), 0) FROM panel_clips"),
         "limit": settings.video_spend_limit_usd, "note": "VIDEO_SPEND_LIMIT_USD"},
        {"key": "course", "name": "Course watching", "account": "Google Cloud",
         "spent": _sum(conn, "SELECT coalesce(sum(est_cost_usd), 0) FROM course_notes"),
         "limit": settings.course_spend_limit_usd, "note": "COURSE_SPEND_LIMIT_USD"},
    ]


def stage_estimate(conn, settings, stage: str) -> float | None:
    """Typical cost of one run of a stage: the average of its last ten paid attempts, else its cap."""
    avg = _sum(conn, """SELECT coalesce(avg(c), 0) FROM (SELECT a.est_cost_usd AS c FROM job_attempts a
                        JOIN jobs j ON j.id = a.job_id WHERE j.stage = %s AND a.est_cost_usd > 0
                        ORDER BY a.id DESC LIMIT 10) t""", (stage,))
    if avg:
        return avg
    return {"research": settings.research_max_cost_usd, "script": settings.script_max_cost_usd}.get(stage)


def image_estimate(settings, panels: int) -> float:
    from app.adapters.vertex import ImagePrices
    from app.control.images import estimate_cost

    prices = ImagePrices(settings.image_usd_per_mtok_in, settings.image_usd_per_mtok_out_text,
                         settings.image_usd_per_mtok_out_image)
    return round(estimate_cost(prices, settings.image_size) * panels, 4)


# --- agents --------------------------------------------------------------------------------------------------

def _jobs(conn, episode_id: int, stages: tuple[str, ...]) -> list[dict]:
    return _rows(conn.execute(
        """SELECT j.id, j.stage, j.status, j.attempt_count, j.max_attempts, j.blocked_owner,
                  coalesce(j.blocked_detail, j.failure_reason) AS detail, j.created_at, j.finished_at,
                  (SELECT coalesce(sum(a.est_cost_usd), 0) FROM job_attempts a WHERE a.job_id = j.id) AS cost
           FROM jobs j WHERE j.episode_id = %s AND j.stage = ANY(%s) ORDER BY j.created_at DESC, j.id DESC""",
        (episode_id, list(stages))))


def _newest(jobs: list[dict], stage: str) -> dict | None:
    return next((j for j in jobs if j["stage"] == stage), None)


def _log(conn, episode_id: int, stages: tuple[str, ...], limit: int = 40) -> list[dict]:
    rows = conn.execute(
        """SELECT a.id, j.stage, a.attempt_no, a.outcome, a.started_at, a.finished_at, a.error, a.log
           FROM job_attempts a JOIN jobs j ON j.id = a.job_id
           WHERE j.episode_id = %s AND j.stage = ANY(%s) ORDER BY a.id DESC LIMIT 4""",
        (episode_id, list(stages))).fetchall()
    out: list[dict] = []
    for aid, stage, n, outcome, started, finished, error, entries in rows:
        items = _json(entries) or []
        out.append({"at": started, "text": f"{STAGE_LABELS.get(stage, stage)} · attempt {n} started", "kind": "start"})
        for e in items:
            extra = {k: v for k, v in e.items() if k not in ("at", "msg")}
            detail = ", ".join(f"{k}: {v}" for k, v in extra.items() if v not in (None, [], {}, ""))
            out.append({"at": e.get("at"), "text": e.get("msg", "") + (f" ({detail[:200]})" if detail else ""),
                        "kind": "log"})
        if finished:
            text = f"Attempt {n} {outcome}" + (f": {error[:300]}" if error else "")
            out.append({"at": finished, "text": text, "kind": "end" if outcome == "succeeded" else "problem"})
    out.sort(key=lambda x: str(x["at"] or ""), reverse=True)
    return out[:limit]


def _summaries(conn, episode_id: int, stages: tuple[str, ...]) -> list[dict]:
    rows = _rows(conn.execute(
        """SELECT stage, outcome, what_i_did, open_issues, key_decisions, created_at FROM job_summaries
           WHERE episode_id = %s AND stage = ANY(%s) ORDER BY id DESC LIMIT 3""", (episode_id, list(stages))))
    for r in rows:
        r["open_issues"] = _json(r["open_issues"]) or []
        r["key_decisions"] = _json(r["key_decisions"]) or []
    return rows


def notes(conn, episode_id: int, agent: int) -> list[dict]:
    return _rows(conn.execute(
        """SELECT id, note, created_by, created_at, used_by, used_at FROM station_notes
           WHERE episode_id = %s AND agent = %s ORDER BY id DESC LIMIT 30""", (episode_id, agent)))


def _storyboard(conn, ep: dict) -> dict | None:
    if not ep["current_storyboard_revision_id"]:
        return None
    row = conn.execute("SELECT revision, handoff_status, content FROM document_revisions WHERE id = %s",
                       (ep["current_storyboard_revision_id"],)).fetchone()
    return {"revision": row[0], "status": row[1], "content": _json(row[2]) or {}} if row else None


def _brief(conn, ep: dict) -> dict | None:
    if not ep["current_brief_revision_id"]:
        return None
    row = conn.execute("SELECT id, revision, handoff_status, content FROM document_revisions WHERE id = %s",
                       (ep["current_brief_revision_id"],)).fetchone()
    return {"id": row[0], "revision": row[1], "status": row[2], "content": _json(row[3]) or {}} if row else None


def open_claims(conn, ep: dict) -> list[dict]:
    """Claims Agent 1 couldn't verify and you haven't decided yet (they need a first-hand check)."""
    brief = _brief(conn, ep)
    if not brief or not ep["live"]:
        return []
    decided = {r[0] for r in conn.execute("SELECT claim_key FROM research_confirmations WHERE brief_revision_id = %s",
                                          (brief["id"],)).fetchall()}
    return [{"claim_id": c.get("claim_id"), "statement": c.get("statement"), "gap": c.get("gap"),
             "kind": c.get("kind")}
            for c in brief["content"].get("claims", [])
            if c.get("status") == "needs_research" and c.get("claim_id") not in decided]


def panel_images(conn, ep: dict) -> list[dict]:
    """The current storyboard's images: the newest attempt per panel."""
    if not ep["current_storyboard_revision_id"]:
        return []
    return _rows(conn.execute(
        """SELECT DISTINCT ON (p.panel_id) p.id, p.panel_id, p.attempt, p.outcome, p.status, p.error,
                  p.decision_note, p.est_cost_usd AS cost
           FROM panel_images p WHERE p.storyboard_revision_id = %s ORDER BY p.panel_id, p.attempt DESC""",
        (ep["current_storyboard_revision_id"],)))


def tasks(conn, episode_id: int) -> list[dict]:
    return _rows(conn.execute(
        """SELECT id, kind, status, args, result, error, est_cost_usd AS cost, requested_by, created_at, finished_at
           FROM station_tasks WHERE episode_id = %s ORDER BY id DESC LIMIT 5""", (episode_id,)))


def _animatic(conn, ep: dict) -> dict | None:
    """The newest animatic of the current storyboard and whether you approved it."""
    if not ep["current_storyboard_revision_id"]:
        return None
    return _one(conn.execute(
        """SELECT r.id, r.sha256, r.created_at,
                  EXISTS (SELECT 1 FROM animatic_approvals aa WHERE aa.render_id = r.id) AS approved
           FROM renders r WHERE r.episode_id = %s AND r.kind = 'animatic' AND r.storyboard_revision_id = %s
           ORDER BY r.id DESC LIMIT 1""", (ep["id"], ep["current_storyboard_revision_id"])))


def _final(conn, ep: dict) -> dict | None:
    """The Short's newest final cut, and the practice video it came from when it is one."""
    row = _one(conn.execute(
        """SELECT r.id, r.sha256, r.settings->>'file' AS practice_file, r.created_at,
                  (SELECT v.decision FROM reviews v WHERE v.render_id = r.id AND v.stage = 'final'
                   ORDER BY v.id DESC LIMIT 1) AS review
           FROM renders r WHERE r.episode_id = %s AND r.kind = 'final' ORDER BY r.id DESC LIMIT 1""", (ep["id"],)))
    if row:
        row["video"] = f"/media/render/{row['id']}"
    return row


def practice_cuts(conn, ep: dict) -> list[dict]:
    """Practice videos for this Short (from the animation course), with their grades and a link to watch them."""
    from app.control.promote import practice_cuts as cuts

    out = cuts(conn, ep["id"])
    for c in out:
        c["url"] = f"/practice/{ep['code']}/{c['file']}"
    return out


def _release(conn, episode_id: int) -> dict | None:
    return _one(conn.execute(
        """SELECT rl.status, rl.youtube_video_id, rl.metadata_snapshot->>'title' AS title, rl.updated_at
           FROM releases rl WHERE rl.episode_id = %s ORDER BY rl.id DESC LIMIT 1""", (episode_id,)))


def _job_step(jobs: list[dict], stage: str) -> dict:
    j = _newest(jobs, stage)
    state = step_state(j["status"] if j else None)
    words = {"done": "Done", "active": "Working now", "queued": "Queued", "blocked": "Stuck", "todo": "Not started"}
    detail = None
    if j and state == "blocked":
        who = OWNER_WORDS.get(j["blocked_owner"] or "", "")
        detail = (f"Waiting on {who}: " if who else "") + (j["detail"] or "")
    return {"label": STAGE_LABELS[stage], "state": state, "words": words[state], "detail": detail,
            "job_id": j["id"] if j else None}


def _gate(label: str, done: bool, waiting: bool, detail: str | None = None) -> dict:
    state = "done" if done else ("needs_you" if waiting else "todo")
    words = {"done": "Done", "needs_you": "Needs you", "todo": "Not yet"}[state]
    return {"label": label, "state": state, "words": words, "detail": detail, "job_id": None}


def agent_view(conn, settings, code: str, num: int) -> dict:
    if num not in BY_NUM:
        raise NotFound(f"there is no Agent {num}")
    a = BY_NUM[num]
    ep = episode(conn, code)
    jobs = _jobs(conn, ep["id"], a.stages)
    steps: list[dict] = []
    actions: list[dict] = []
    output: dict = {"kind": "none", "text": "Nothing yet."}
    sb = _storyboard(conn, ep)
    any_jobs = conn.execute("SELECT count(*) FROM jobs WHERE episode_id = %s", (ep["id"],)).fetchone()[0]

    if num == 1:
        steps.append(_job_step(jobs, "research"))
        claims = open_claims(conn, ep)
        brief = _brief(conn, ep)
        steps.append(_gate("Your first-hand checks", bool(brief) and not claims, bool(claims),
                           f"{len(claims)} claim(s) to check" if claims else None))
        if brief:
            c = brief["content"]
            verified = [x for x in c.get("claims", []) if x.get("status") == "verified"]
            output = {"kind": "brief", "text": c.get("supported_comparison") or "Brief written.",
                      "items": [f"{x.get('claim_id')}: {x.get('statement')}" for x in verified][:8],
                      "open": claims, "revision": brief["revision"]}
        est = stage_estimate(conn, settings, "research")
        if not any_jobs and ep["status"] == "slated":
            actions.append({"id": "start_research", "label": f"Start {code}", "est": est, "account": a.provider})
        elif brief and (_newest(jobs, "research") or {}).get("status") not in ("queued", "claimed", "retry_wait"):
            actions.append({"id": "rerun_research", "label": "Research again", "est": est, "account": a.provider})
    elif num == 2:
        steps.append(_job_step(jobs, "script"))
        if sb:
            c = sb["content"]
            ed = c.get("editorial") or {}
            steps.append(_gate("Titles & thumbnail frame", bool(ed.get("title_options")), False))
            output = {"kind": "storyboard", "revision": sb["revision"], "titles": ed.get("title_options", []),
                      "narration": ed.get("narration", ""),
                      "items": [f"{p.get('panel_id')} · {str(p.get('purpose', '')).replace('_', ' ')}: "
                                f"{p.get('kristen_line') or p.get('illustration_direction', '')}"
                                for p in c.get("panels", [])]}
            open_notes = [n for n in notes(conn, ep["id"], 2) if not n["used_at"]]
            actions.append({"id": "revise_storyboard", "label": "Rewrite with my notes",
                            "est": stage_estimate(conn, settings, "script"), "account": a.provider,
                            "disabled": None if open_notes else "Send Agent 2 a note first: it rewrites from your notes"})
    elif num == 3:
        imgs = panel_images(conn, ep)
        drawn = [i for i in imgs if i["outcome"] == "generated"]
        approved = [i for i in imgs if i["status"] == "approved"]
        steps.append(_gate("Draw the five panels", len(drawn) >= 5 and len(imgs) >= 5, False,
                           f"{len(drawn)} of 5 drawn" if sb else None))
        steps.append(_gate("Your panel approvals", len(approved) >= 5,
                           any(i["status"] == "proposed" for i in imgs), f"{len(approved)} of 5 approved" if sb else None))
        steps.append(_job_step(jobs, "animatic"))
        anim = _animatic(conn, ep)
        steps.append(_gate("Your animatic approval", bool(anim and anim["approved"]), bool(anim and not anim["approved"])))
        steps.append(_job_step(jobs, "render"))
        output = {"kind": "images", "images": [{**i, "url": f"/media/image/{i['id']}" if i["outcome"] == "generated"
                                                 else None} for i in imgs],
                  "animatic": f"/media/render/{anim['id']}" if anim else None,
                  "practice": practice_cuts(conn, ep), "final": _final(conn, ep)}
        open_task = next((t for t in tasks(conn, ep["id"]) if t["status"] in ("queued", "running")), None)
        missing = [p for p in PANELS if not any(i["panel_id"] == p and i["status"] in ("proposed", "approved")
                                                    for i in imgs)]
        if sb and ep["live"]:
            why = None
            if open_task:
                why = f"Drawing request {open_task['id']} is {open_task['status']}"
            elif not missing:
                why = "Every panel has an image waiting for you or approved; reject one in Approvals to redraw it"
            actions.append({"id": "draw_panels", "label": f"Draw {len(missing) or 'missing'} panel(s)",
                            "est": image_estimate(settings, len(missing)) if missing else None,
                            "account": a.provider, "disabled": why, "panels": missing})
    elif num == 4:
        steps += [_job_step(jobs, "editorial_animatic"), _job_step(jobs, "editorial_final")]
        reviews = _rows(conn.execute(
            """SELECT v.stage, v.decision, v.defect, v.required_change, v.next_owner, v.beat_id, v.release_checks,
                      v.created_at FROM reviews v JOIN renders r ON r.id = v.render_id
               WHERE r.episode_id = %s ORDER BY v.id DESC LIMIT 8""", (ep["id"],)))
        output = {"kind": "reviews", "reviews": reviews}
    elif num == 5:
        final = _one(conn.execute(
            """SELECT id FROM approvals WHERE episode_id = %s AND kind = 'final_release' AND invalidated_at IS NULL""",
            (ep["id"],)))
        waiting = bool(conn.execute(
            """SELECT 1 FROM renders r WHERE r.episode_id = %s AND r.kind = 'final' AND EXISTS (SELECT 1 FROM reviews v
               WHERE v.render_id = r.id AND v.stage = 'final' AND v.decision = 'pass')""", (ep["id"],)).fetchone())
        steps.append(_gate("Your release approval", bool(final), waiting and not final))
        steps += [_job_step(jobs, "publish"), _job_step(jobs, "reporting"), _job_step(jobs, "memory")]
        rel = _release(conn, ep["id"])
        if rel:
            vid = rel["youtube_video_id"]
            output = {"kind": "release", "text": f"{rel['status'].replace('_', ' ')} · “{rel['title']}”",
                      "studio": f"https://studio.youtube.com/video/{vid}/edit" if vid else None}
    else:
        steps.append(_job_step(jobs, "merchandising"))
        pkg = _one(conn.execute("""SELECT status, placement, product_name, no_match_reason FROM affiliate_packages
                                   WHERE episode_id = %s ORDER BY id DESC LIMIT 1""", (ep["id"],)))
        if pkg:
            what = pkg["product_name"] or pkg["no_match_reason"] or pkg["placement"]
            output = {"kind": "text", "text": f"Affiliate package ({pkg['status']}): {what}"}

    for j in jobs:
        if j["status"] in ("blocked", "exhausted"):
            actions.append({"id": "retry_job", "job_id": j["id"], "label": f"Retry: {STAGE_LABELS[j['stage']]}",
                            "est": stage_estimate(conn, settings, j["stage"]), "account": a.provider})

    status = agent_status([s["state"] if s["state"] != "needs_you" else "blocked" for s in steps])
    return {
        "num": a.num, "name": a.name, "role": a.role, "hands_off_to": a.hands_off_to, "provider": a.provider,
        "notes_reach": a.notes_reach, "episode": {k: ep[k] for k in ("code", "character", "topic", "status", "live",
                                                                     "film", "clip_title")},
        "status": status, "steps": steps, "jobs": jobs, "log": _log(conn, ep["id"], a.stages),
        "summaries": _summaries(conn, ep["id"], a.stages), "notes": notes(conn, ep["id"], num),
        "tasks": tasks(conn, ep["id"]) if num == 3 else [], "output": output, "actions": actions,
    }


def agents_summary(conn, code: str) -> list[dict]:
    """Badge per agent for the tab bar."""
    ep = episode(conn, code)
    out = []
    for a in AGENTS:
        jobs = _jobs(conn, ep["id"], a.stages)
        states = [step_state(_newest(jobs, s)["status"]) for s in a.stages if _newest(jobs, s)]
        out.append({"num": a.num, "status": agent_status(states) if states else "todo"})
    return out


# --- approvals -----------------------------------------------------------------------------------------------

def approvals(conn) -> dict:
    """Everything waiting on the editor, across every Short."""
    finals = []
    for code, render_id, sha, practice_file in conn.execute(
            """SELECT e.episode_code, r.id, r.sha256, r.settings->>'file'
               FROM renders r JOIN episodes e ON e.id = r.episode_id JOIN assets a ON a.id = r.media_asset_id
               WHERE r.kind = 'final'
                 AND EXISTS (SELECT 1 FROM reviews v WHERE v.render_id = r.id AND v.stage = 'final' AND v.decision = 'pass')
                 AND NOT EXISTS (SELECT 1 FROM approvals ap WHERE ap.render_id = r.id AND ap.invalidated_at IS NULL)
                 AND NOT EXISTS (SELECT 1 FROM approvals ap2 WHERE ap2.episode_id = r.episode_id
                                 AND ap2.kind = 'final_release' AND ap2.invalidated_at IS NULL)
               ORDER BY r.created_at""").fetchall():
        ep = episode(conn, code)
        sbrow = conn.execute("""SELECT d.content FROM renders r JOIN document_revisions d ON d.id = r.storyboard_revision_id
                                WHERE r.id = %s""", (render_id,)).fetchone()
        content = _json(sbrow[0]) if sbrow else {}
        review = _one(conn.execute(
            """SELECT decision, release_checks, created_at FROM reviews WHERE render_id = %s AND stage = 'final'
               ORDER BY id DESC LIMIT 1""", (render_id,)))
        finals.append({"code": code, "character": ep["character"], "topic": ep["topic"], "render_id": render_id,
                       "sha256": sha, "video": f"/media/render/{render_id}", "practice_file": practice_file,
                       "titles": (content.get("editorial") or {}).get("title_options", []),
                       "review": review})
    animatics = []
    for ep_id, code, character, render_id, sha in conn.execute(
            """SELECT e.id, e.episode_code, e.character, r.id, r.sha256 FROM episodes e
               JOIN LATERAL (SELECT id, sha256 FROM renders WHERE episode_id = e.id AND kind = 'animatic'
                             AND storyboard_revision_id = e.current_storyboard_revision_id
                             ORDER BY id DESC LIMIT 1) r ON true
               WHERE NOT EXISTS (SELECT 1 FROM animatic_approvals aa WHERE aa.render_id = r.id)
               ORDER BY e.slate_number""").fetchall():
        review = _one(conn.execute(
            """SELECT decision, defect, required_change FROM reviews WHERE render_id = %s AND stage = 'animatic'
               ORDER BY id DESC LIMIT 1""", (render_id,)))
        animatics.append({"code": code, "character": character, "render_id": render_id, "sha256": sha,
                          "video": f"/media/render/{render_id}", "review": review})
    images = _rows(conn.execute(
        """SELECT DISTINCT ON (p.storyboard_revision_id, p.panel_id) e.episode_code AS code, p.id, p.panel_id,
                  p.attempt, p.status
           FROM panel_images p JOIN episodes e ON e.id = p.episode_id
           WHERE p.storyboard_revision_id = e.current_storyboard_revision_id AND p.outcome = 'generated'
           ORDER BY p.storyboard_revision_id, p.panel_id, p.attempt DESC"""))
    images = [dict(i, url=f"/media/image/{i['id']}") for i in images if i["status"] == "proposed"]
    claims = []
    for (code,) in conn.execute("""SELECT episode_code FROM episodes WHERE live AND current_brief_revision_id IS NOT NULL
                                   ORDER BY slate_number""").fetchall():
        for c in open_claims(conn, episode(conn, code)):
            claims.append({"code": code, **c})
    from app.control.cast3d import status as cast3d_status

    cast3d = [dict(m, preview_url=f"/media/cast3d/{m['slug']}" if m["preview"] else None)
              for m in cast3d_status(conn)]
    cast3d_waiting = [m for m in cast3d if m["state"] == "waiting"]
    return {"finals": finals, "animatics": animatics, "images": images, "claims": claims,
            "cast3d": cast3d, "count": len(finals) + len(animatics) + len(images) + len(claims) + len(cast3d_waiting)}


# --- history -------------------------------------------------------------------------------------------------

HISTORY_TYPES = ("run", "approval", "chat", "note", "task", "action")


def history(conn, kind: str = "", query: str = "", limit: int = 200) -> list[dict]:
    """Every past session, newest first: agent runs, approvals and other actions, chats, notes, requests."""
    rows = _rows(conn.execute(
        """SELECT * FROM (
             SELECT coalesce(a.finished_at, a.started_at) AS at, 'run' AS type, e.episode_code AS code,
                    j.stage || ' attempt ' || a.attempt_no || ': ' || a.outcome
                      || coalesce(' · ' || left(a.error, 200), '') AS what,
                    a.est_cost_usd AS cost, a.worker_id AS who, 'attempt:' || a.id AS ref
             FROM job_attempts a JOIN jobs j ON j.id = a.job_id JOIN episodes e ON e.id = j.episode_id
           UNION ALL
             SELECT l.at, CASE WHEN l.action LIKE 'approval.%%' OR l.action LIKE 'animatic.approve%%' THEN 'approval'
                               ELSE 'action' END,
                    CASE WHEN l.entity = 'episode' THEN l.entity_id END,
                    l.action || CASE WHEN l.detail <> '{}'::jsonb THEN ' · ' || left(l.detail::text, 200) ELSE '' END,
                    NULL, l.db_user, 'audit:' || l.id
             FROM audit_log l
           UNION ALL
             SELECT c.created_at, 'chat', e.episode_code, c.title,
                    (SELECT sum(m.est_cost_usd) FROM station_chat_messages m WHERE m.chat_id = c.id), c.created_by,
                    'chat:' || c.id
             FROM station_chats c LEFT JOIN episodes e ON e.id = c.episode_id
           UNION ALL
             SELECT n.created_at, 'note', e.episode_code, 'Note to Agent ' || n.agent || ': ' || left(n.note, 200)
                      || CASE WHEN n.used_at IS NOT NULL THEN ' (used by ' || n.used_by || ')' ELSE '' END,
                    NULL, n.created_by, 'note:' || n.id
             FROM station_notes n JOIN episodes e ON e.id = n.episode_id
           UNION ALL
             SELECT t.created_at, 'task', e.episode_code,
                    replace(t.kind, '_', ' ') || ' request: ' || t.status || coalesce(' · ' || left(t.error, 200), ''),
                    t.est_cost_usd, t.requested_by, 'task:' || t.id
             FROM station_tasks t JOIN episodes e ON e.id = t.episode_id
           ) h
           WHERE (%s = '' OR h.type = %s) AND (%s = '' OR h.what ILIKE %s OR h.code ILIKE %s)
           ORDER BY h.at DESC NULLS LAST LIMIT %s""",
        (kind, kind, query.strip(), f"%{query.strip()}%", f"%{query.strip()}%", limit)))
    for r in rows:
        r["cost"] = _money(r["cost"]) if r["cost"] is not None else None
    return rows


# --- chat ----------------------------------------------------------------------------------------------------

def chats(conn, limit: int = 30) -> list[dict]:
    return _rows(conn.execute(
        """SELECT c.id, c.title, e.episode_code AS code, c.created_at,
                  (SELECT coalesce(sum(m.est_cost_usd), 0) FROM station_chat_messages m WHERE m.chat_id = c.id) AS cost
           FROM station_chats c LEFT JOIN episodes e ON e.id = c.episode_id ORDER BY c.id DESC LIMIT %s""", (limit,)))


def chat_estimate(conn) -> float:
    """Typical cost of one chat answer: the average of the last ten, else a conservative guess."""
    return _sum(conn, """SELECT coalesce(avg(c), 0.03) FROM (SELECT est_cost_usd AS c FROM station_chat_messages
                         WHERE role = 'assistant' ORDER BY id DESC LIMIT 10) t""") or 0.03


def chat_messages(conn, chat_id: int) -> list[dict]:
    return _rows(conn.execute(
        """SELECT id, role, content, est_cost_usd AS cost, created_at FROM station_chat_messages
           WHERE chat_id = %s ORDER BY id""", (chat_id,)))


def chat_context(conn, settings, code: str | None) -> str:
    """What Claude may read for one question: the Short's state across all six agents, plus the queue."""
    parts: list[str] = []
    waiting = approvals(conn)
    parts.append(f"Waiting on the editor across all Shorts: {len(waiting['finals'])} final cut(s), "
                 f"{len(waiting['animatics'])} animatic(s), {len(waiting['images'])} panel image(s), "
                 f"{len(waiting['claims'])} research claim(s).")
    parts.append("Spend so far (estimates): " + "; ".join(
        f"{m['name']} ${m['spent']:.2f}" + (f" of ${m['limit']:g}" if m["limit"] else "") for m in spend(conn, settings)))
    if code:
        ep = episode(conn, code)
        parts.append(f"SHORT {ep['code']}: {ep['character']} · {ep['topic']} · film {ep['film']} "
                     f"(clip '{ep['clip_title']}') · comic lead {ep['comic_lead']} · status {ep['status']}"
                     f"{' · live' if ep['live'] else ' · fixture'}")
        for a in AGENTS:
            v = agent_view(conn, settings, code, a.num)
            steps = "; ".join(f"{s['label']}: {s['words']}" + (f" ({s['detail']})" if s["detail"] else "")
                              for s in v["steps"])
            parts.append(f"Agent {a.num} · {a.name}: {steps}")
            for s in v["summaries"][:1]:
                parts.append(f"  Latest summary ({s['stage']}, {s['outcome']}): {s['what_i_did'][:600]}"
                             + (f" Open issues: {'; '.join(map(str, s['open_issues']))[:300]}" if s["open_issues"] else ""))
            open_notes = [n["note"] for n in v["notes"] if not n["used_at"]]
            if open_notes:
                parts.append("  Editor's notes not yet used: " + " | ".join(open_notes)[:500])
            if a.num == 2 and v["output"].get("kind") == "storyboard":
                o = v["output"]
                parts.append(f"  Storyboard r{o['revision']} titles: {' | '.join(o['titles'])}")
                parts.append(f"  Narration: {o['narration'][:1200]}")
            if a.num == 4:
                for r in v["output"].get("reviews", [])[:4]:
                    parts.append(f"  Review ({r['stage']}): {r['decision']}"
                                 + (f" · {r['defect']} → {r['required_change']} (owner {r['next_owner']})"
                                    if r["decision"] != "pass" else ""))
    return "\n".join(parts)


def default(o):
    """json.dumps default for rows (dates, decimals)."""
    if isinstance(o, datetime):
        return o.isoformat()
    try:
        return float(o)
    except (TypeError, ValueError):
        return str(o)
