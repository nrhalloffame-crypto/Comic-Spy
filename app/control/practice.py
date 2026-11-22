"""Animation course, Phase 4: a practice run on an episode for one module (docs/plan/animation_course.md).

plan    (worker service, Claude) Agent 2 is briefed with the module's cards as rules, by ID, and writes a motion
        plan for each panel; it must report on every card (applied / not relevant) in its work summary. If an
        earlier attempt was graded, Agent 4's feedback is part of the brief (the plan's one redo).
render  (render service) Agent 3 re-renders the episode's current storyboard as a preview file with that plan:
        eased moves that wait and settle (R1) and cues that settle in (R2). Reuses the approved panels, depth
        maps, Kristen's narration and the animatic's cue positions; nothing is paid for. Also writes a side-by-side
        with the current final cut.
grade   (render service, Gemini) Agent 4 watches the preview and checks it against every card's check.
Practice runs never touch the episode's real renders, reviews or approvals.
"""
from __future__ import annotations

import datetime as dt
import json
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import yaml

from app.config import REPO_ROOT
from app.knowledge.report import INSTRUCTIONS, check_summary, normalize, with_summary
from app.workers import live_render as lr

CARDS_DIR = REPO_ROOT / "data" / "course" / "cards"
AGENT_KEYS = {"script": "agent2", "render": "agent3"}


class PracticeError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# Cards
# ---------------------------------------------------------------------------

def load_cards(module: str) -> list[dict]:
    path = CARDS_DIR / f"{module}.yaml"
    if not path.is_file():
        raise PracticeError(f"no cards for {module} yet ({path.name})")
    return yaml.safe_load(path.read_text(encoding="utf-8"))["cards"]


def cards_text(cards: list[dict]) -> str:
    out = []
    for c in cards:
        lines = [f"[{c['id']}] (course card) {c['title']}", f"Principle: {c['principle']}"]
        for key, label in (("agent2", "Agent 2 (storyboard)"), ("agent3", "Agent 3 (render)")):
            if c["do"].get(key):
                lines.append(f"{label}: {c['do'][key]}")
        lines += [f"Done wrong: {c['done_wrong']}", f"Agent 4 checks: {c['check']}"]
        out.append("\n".join(lines))
    return "\n\n".join(out)


# ---------------------------------------------------------------------------
# Plan (Agent 2)
# ---------------------------------------------------------------------------

PANEL_SCHEMA = {
    "type": "object",
    "properties": {
        "panel_id": {"type": "string", "enum": ["P1", "P2", "P3", "P4", "P5"]},
        "move": {"type": "string", "enum": list(lr.MOTION_MOVES)},
        "strength": {"type": "string", "enum": list(lr.MOTION_STRENGTHS)},
        "direction": {"type": "string", "enum": list(lr.MOTION_DIRECTIONS)},
        "ease": {"type": "string", "enum": list(lr.MOTION_EASES)},
        "still_beat_s": {"type": "number", "description": "seconds still before the move starts (0-1)"},
        "settle_s": {"type": "number", "description": "seconds still after the move, before the cut (0.2-2)"},
        "cue_style": {"type": "string", "enum": list(lr.CUE_STYLES)},
        "line_of_action": {"type": "string", "description": "the panel's direction of force, or 'none'"},
        "feel": {"type": "string", "description": "how the move should feel, in a few words"},
        "cards_applied": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["panel_id", "move", "strength", "direction", "ease", "still_beat_s", "settle_s", "cue_style",
                 "line_of_action", "feel", "cards_applied"],
}
PLAN_SCHEMA = {
    "type": "object",
    "properties": {"panels": {"type": "array", "items": PANEL_SCHEMA, "minItems": 5, "maxItems": 5}},
    "required": ["panels"],
}

PLAN_SYSTEM = """You are Agent 2, the storyboard writer for Comic Spy, practising the animation course. Comic Spy makes \
vertical Shorts: five still illustrated panels (P1 question, P2 screen evidence, P3 comic evidence, P4 comparison \
reveal, P5 payoff) brought to life by camera motion, narrated by Kristen. Write the MOTION PLAN for each panel of \
the Short below. The renderer can do, per panel:
- move: push_in (slow zoom toward the centre), parallax (depth layers move apart; ONLY for panels marked 'has depth \
layers'), or hold (no move);
- strength: gentle | medium | strong; direction: left | right | up | down | none (drift that follows the line of \
action); ease: ease_in_out | ease_out | linear (linear only for mechanical motion);
- still_beat_s: seconds the panel stays still before its move (0-1); settle_s: seconds still after the move before \
the cut (0.2-2). The move happens in between and always gets at least 40% of the panel;
- cue_style for the panel's arrows and circles: snap (quick arrival, one small overshoot) or draw (slower ease-in).
There are no animated AI clips in this practice run.

Apply the course cards below. They are your rules for this job.

{cards}

{instructions}"""


def episode_context(conn, episode_code: str) -> tuple[dict, list[dict]]:
    """(episode, panels): what Agent 2 needs to plan motion, from the current storyboard and its renders."""
    from app.contracts.handoffs import Storyboard
    from app.control.depth import depth_for
    from app.control.images import approved_images

    row = conn.execute("""SELECT e.id, e.topic, r.id, r.content FROM episodes e JOIN document_revisions r
                          ON r.id = e.current_storyboard_revision_id WHERE e.episode_code = %s""",
                       (episode_code,)).fetchone()
    if not row:
        raise PracticeError(f"{episode_code} has no storyboard yet")
    episode_id, topic, rev_id, content = row
    sb = Storyboard.model_validate(content)
    approved = approved_images(conn, rev_id, sb)
    anim = conn.execute("""SELECT settings FROM renders WHERE kind = 'animatic' AND storyboard_revision_id = %s
                           ORDER BY id DESC LIMIT 1""", (rev_id,)).fetchone()
    cues = (anim[0] or {}).get("cues", []) if anim else []
    panels = []
    for p in sb.panels:
        beats = [b for b in sb.beats if b.panel_id == p.panel_id]
        a = approved.get(p.panel_id)
        panels.append({
            "panel_id": p.panel_id, "purpose": p.purpose, "kristen_line": p.kristen_line,
            "art": p.illustration_direction, "framing": p.framing, "transition": p.transition,
            "seconds": round(sum(b.short.end - b.short.start for b in beats), 1),
            "narration": " ".join(b.voiceover for b in beats),
            "has_depth_layers": bool(a and depth_for(conn, a["asset_key"])),
            "cues": [c["kind"] + (f" labelled {c['label']!r}" if c.get("label") else "")
                     for c in cues if c["beat_id"] in {b.beat_id for b in beats}],
        })
    return {"id": episode_id, "code": episode_code, "topic": topic, "revision": sb.revision}, panels


def check_plan(plan: dict, panels: list[dict]) -> list[str]:
    problems = []
    got = [p.get("panel_id") for p in plan.get("panels") or []]
    if sorted(got) != ["P1", "P2", "P3", "P4", "P5"]:
        problems.append(f"plan must cover P1-P5 exactly once; got {got}")
    depth = {p["panel_id"]: p["has_depth_layers"] for p in panels}
    for p in plan.get("panels") or []:
        pid = p.get("panel_id")
        if p.get("move") == "parallax" and not depth.get(pid):
            problems.append(f"{pid}: parallax needs depth layers and this panel has none; use push_in or hold")
        if not 0 <= float(p.get("still_beat_s", 0)) <= 1:
            problems.append(f"{pid}: still_beat_s must be 0-1")
        if not 0.2 <= float(p.get("settle_s", 0)) <= 2:
            problems.append(f"{pid}: settle_s must be 0.2-2")
    return problems


def plan_prompt(episode: dict, panels: list[dict], feedback: dict | None, problems: list[str] | None,
                previous: dict | None) -> str:
    parts = [f"Short {episode['code']} (storyboard revision {episode['revision']}): {episode['topic']}", "",
             "PANELS:"]
    for p in panels:
        parts.append(f"- {p['panel_id']} {p['purpose']} · about {p['seconds']}s · "
                     f"{'has depth layers' if p['has_depth_layers'] else 'no depth layers'}\n"
                     f"  Narration: {p['narration']}\n  Art: {p['art']}\n  Framing: {p['framing']}\n"
                     f"  Cues on this panel: {', '.join(p['cues']) or 'none'}")
    if feedback:
        parts += ["", "AGENT 4 GRADED YOUR LAST ATTEMPT. Fix every failed card:",
                  "\n".join(f"- [{c['id']}] {c['status']}: {c['note']}" for c in feedback.get("cards", [])
                            if c.get("status") == "fail") or "(no failed cards)",
                  "Top fixes: " + "; ".join(feedback.get("top_fixes", []))]
    if problems:
        parts += ["", "YOUR PREVIOUS PLAN FAILED THESE CHECKS. Return a complete new plan with every one fixed:",
                  "\n".join(f"- {x}" for x in problems), "", "Previous plan:", json.dumps(previous)[:8000]]
    return "\n".join(parts)


def _latest(conn, episode_id: int, module: str, step: str):
    return conn.execute("""SELECT id, attempt, content, created_at FROM course_practice
                           WHERE episode_id = %s AND module = %s AND step = %s ORDER BY id DESC LIMIT 1""",
                        (episode_id, module, step)).fetchone()


def make_plan(conn, claude, *, episode_code: str, module: str, max_tokens: int = 12000) -> dict:
    cards = load_cards(module)
    rule_ids = [c["id"] for c in cards]
    episode, panels = episode_context(conn, episode_code)
    last_plan = _latest(conn, episode["id"], module, "plan")
    last_grade = _latest(conn, episode["id"], module, "grade")
    feedback = last_grade[2] if last_grade and last_plan and last_grade[0] > last_plan[0] else None
    attempt = (last_plan[1] + 1) if last_plan else 1
    system = PLAN_SYSTEM.format(cards=cards_text(cards), instructions=INSTRUCTIONS)
    schema = with_summary(PLAN_SCHEMA)
    problems, draft, cost, model = None, None, 0.0, ""
    for _ in (1, 2):
        res = claude.structured(system=system, user=plan_prompt(episode, panels, feedback, problems, draft),
                                schema=schema, max_tokens=max_tokens)
        cost, draft, model = cost + res.usage.cost_usd, res.data, res.model
        problems = check_plan(draft, panels) + check_summary(draft.get("work_summary"), rule_ids)
        if not problems:
            break
    if problems:
        raise PracticeError("Agent 2's plan failed its checks twice: " + "; ".join(problems)[:800])
    content = {"panels": sorted(draft["panels"], key=lambda p: p["panel_id"]),
               "work_summary": normalize(draft["work_summary"], rule_ids), "cards": rule_ids,
               "feedback_from": last_grade[0] if feedback else None, "context": panels}
    conn.execute("""INSERT INTO course_practice (episode_id, module, step, attempt, content, model, est_cost_usd)
                    VALUES (%s, %s, 'plan', %s, %s::jsonb, %s, %s)""",
                 (episode["id"], module, attempt, json.dumps(content), model, round(cost, 6)))
    return {"attempt": attempt, "cost": cost, **content}


# ---------------------------------------------------------------------------
# Render (Agent 3)
# ---------------------------------------------------------------------------

def motions_from(plan: dict) -> dict[str, lr.Motion]:
    return {p["panel_id"]: lr.Motion(move=p["move"], strength=p["strength"], direction=p["direction"],
                                     ease=p["ease"], still_beat=float(p["still_beat_s"]),
                                     settle=float(p["settle_s"]), cue_style=p["cue_style"])
            for p in plan["panels"]}


def side_by_side(settings, left: Path, right: Path, out: Path, labels: tuple[str, str]) -> Path:
    font = str(settings.render_font_file)
    graph = ";".join([
        f"[{i}:v]scale=540:960,setsar=1,drawtext=fontfile={font}:text='{t}':fontsize=34:fontcolor=white:"
        f"box=1:boxcolor=black@0.6:boxborderw=10:x=(w-text_w)/2:y=24[v{i}]" for i, t in enumerate(labels)]
        + ["[v0][v1]hstack=inputs=2[v]"])
    r = subprocess.run([settings.ffmpeg_bin, "-y", "-v", "error", "-i", str(left), "-i", str(right),
                        "-filter_complex", graph, "-map", "[v]", "-map", "1:a?", "-c:v", "libx264", "-preset",
                        "veryfast", "-crf", "22", "-c:a", "aac", "-shortest", str(out)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise PracticeError(f"side-by-side failed: {r.stderr.strip()[-400:]}")
    return out


def render_practice(conn, store, settings, *, episode_code: str, module: str, out_dir: Path) -> dict:
    from app.adapters.storage import sha256_file
    from app.control.depth import preview_inputs

    episode_id = conn.execute("SELECT id FROM episodes WHERE episode_code = %s", (episode_code,)).fetchone()[0]
    plan_row = _latest(conn, episode_id, module, "plan")
    if not plan_row:
        raise PracticeError(f"no {module} motion plan for {episode_code}; run the plan step first")
    plan = plan_row[2]
    motions = motions_from(plan)
    final = conn.execute("""SELECT m.object_key, r.sha256, r.id FROM renders r JOIN assets m ON m.id = r.media_asset_id
                            WHERE r.episode_id = %s AND r.kind = 'final' ORDER BY r.id DESC LIMIT 1""",
                         (episode_id,)).fetchone()
    settings.render_tmp_dir.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%d-%H%M%S")
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=settings.render_tmp_dir, prefix="practice-") as tmpdir:
        tmp = Path(tmpdir)
        sb, panels, depths, audio, cues = preview_inputs(conn, store, episode_code, tmp)
        use_depth = {pid: d for pid, d in depths.items() if motions.get(pid) and motions[pid].move == "parallax"}
        media, _, checks, tl = lr.render_animatic(settings, sb, panels, audio, cues, tmp, name="practice",
                                                  depths=use_depth, motions=motions)
        if not checks.passed:
            raise PracticeError(f"practice render failed its technical checks: {checks.errors}")
        dest = out_dir / f"practice-{module}-a{plan_row[1]}-{stamp}.mp4"
        shutil.copyfile(media, dest)
        compare = None
        if final:
            cut = store.fetch(final[0], tmp / "final.mp4")
            if sha256_file(cut) == final[1]:
                compare = side_by_side(settings, cut, dest, out_dir / f"compare-{module}-a{plan_row[1]}-{stamp}.mp4",
                                       ("Current cut", f"Practice {module}"))
    content = {"plan_id": plan_row[0], "file": str(dest), "compare_file": str(compare) if compare else None,
               "seconds": round(tl.total, 2), "final_render_id": final[2] if final else None,
               "motions": {pid: vars(m) for pid, m in motions.items()}}
    conn.execute("""INSERT INTO course_practice (episode_id, module, step, attempt, content)
                    VALUES (%s, %s, 'render', %s, %s::jsonb)""",
                 (episode_id, module, plan_row[1], json.dumps(content)))
    return content


# ---------------------------------------------------------------------------
# Grade (Agent 4)
# ---------------------------------------------------------------------------

GRADE_PROMPT = """You are Agent 4, the reviewer for Comic Spy, grading a practice render from the animation course. \
Watch the attached vertical Short (with sound). The storyboard writer planned this motion for each panel:
{plan}

Check the video against every course card below. For each card answer pass, fail or not_applicable (only when the \
video has nothing the card is about, e.g. no animated AI clips), with a one-sentence note and the m:ss where you \
saw it (null if not applicable). Judge what is on screen, not the plan.

{cards}

Return JSON only:
{{"cards": [{{"id": "C-M3-01", "status": "pass" | "fail" | "not_applicable", "note": "string", "at": "m:ss" or null}}],
  "summary": "two sentences on how the motion feels overall",
  "top_fixes": ["the most important changes, at most three"]}}
Give one entry for EVERY card ID. Don't invent problems."""


def parse_grade(data: dict, rule_ids: list[str]) -> dict:
    by_id = {str(c.get("id")): c for c in data.get("cards") or [] if isinstance(c, dict)}
    cards = []
    for rid in rule_ids:
        c = by_id.get(rid) or {}
        status = c.get("status") if c.get("status") in ("pass", "fail", "not_applicable") else "fail"
        note = str(c.get("note") or ("not graded" if rid not in by_id else "")).strip()[:400]
        at = c.get("at") if isinstance(c.get("at"), str) else None
        cards.append({"id": rid, "status": status, "note": note, "at": at})
    graded = [c for c in cards if c["status"] != "not_applicable"]
    passed = sum(c["status"] == "pass" for c in graded)
    score = round(passed / len(graded), 3) if graded else 0.0
    return {"cards": cards, "passed": passed, "graded": len(graded), "score": score,
            "result": "pass" if score >= 0.8 else "redo",
            "summary": str(data.get("summary") or "").strip()[:800],
            "top_fixes": [str(x)[:300] for x in (data.get("top_fixes") or [])][:3]}


def grade_practice(conn, gemini, settings, *, episode_code: str, module: str, report_dir: Path) -> dict:
    cards = load_cards(module)
    episode_id = conn.execute("SELECT id FROM episodes WHERE episode_code = %s", (episode_code,)).fetchone()[0]
    render_row = _latest(conn, episode_id, module, "render")
    if not render_row:
        raise PracticeError(f"no {module} practice render for {episode_code}; run the render step first")
    media = Path(render_row[2]["file"])
    if not media.is_file():
        raise PracticeError(f"practice video {media} is missing")
    plan = conn.execute("SELECT content FROM course_practice WHERE id = %s",
                        (render_row[2]["plan_id"],)).fetchone()[0]
    plan_text = "\n".join(f"- {p['panel_id']}: {p['move']} {p['strength']} {p['direction']}, {p['ease']}, still "
                          f"{p['still_beat_s']}s then settle {p['settle_s']}s, cues {p['cue_style']}; {p['feel']}"
                          for p in plan["panels"])
    res = gemini.json_from_media(settings.reference_model, media.read_bytes(), "video/mp4",
                                 GRADE_PROMPT.format(plan=plan_text, cards=cards_text(cards)))
    grade = parse_grade(res.data, [c["id"] for c in cards])
    grade.update(render_id=render_row[0], file=str(media), compare_file=render_row[2].get("compare_file"))
    conn.execute("""INSERT INTO course_practice (episode_id, module, step, attempt, content, model, est_cost_usd)
                    VALUES (%s, %s, 'grade', %s, %s::jsonb, %s, %s)""",
                 (episode_id, module, render_row[1], json.dumps(grade), res.model, round(res.cost_usd, 6)))
    report_dir.mkdir(parents=True, exist_ok=True)
    report = report_dir / f"practice-{episode_code}-{module}-a{render_row[1]}.md"
    report.write_text(scorecard(episode_code, module, render_row[1], plan, grade, cards), encoding="utf-8")
    grade["report"] = str(report)
    grade["cost"] = res.cost_usd
    return grade


def scorecard(code: str, module: str, attempt: int, plan: dict, grade: dict, cards: list[dict]) -> str:
    titles = {c["id"]: c["title"] for c in cards}
    mark = {"pass": "PASS", "fail": "FAIL", "not_applicable": "n/a"}
    lines = [f"# Practice {module} on {code}, attempt {attempt}: {grade['result'].upper()} "
             f"({grade['passed']}/{grade['graded']} cards)", "", grade["summary"], "",
             "| Card | Result | Note | At |", "| --- | --- | --- | --- |"]
    lines += [f"| {c['id']} {titles.get(c['id'], '')} | {mark[c['status']]} | {c['note']} | {c['at'] or ''} |"
              for c in grade["cards"]]
    if grade["top_fixes"]:
        lines += ["", "**Top fixes**"] + [f"- {f}" for f in grade["top_fixes"]]
    lines += ["", "## Agent 2's motion plan", "| Panel | Move | Still / settle | Cues | Feel |",
              "| --- | --- | --- | --- | --- |"]
    lines += [f"| {p['panel_id']} | {p['move']} {p['strength']} {p['direction']} ({p['ease']}) | "
              f"{p['still_beat_s']}s / {p['settle_s']}s | {p['cue_style']} | {p['feel']} |" for p in plan["panels"]]
    ws = plan.get("work_summary") or {}
    lines += ["", "## Agent 2's card report"] + [f"- [{r['id']}] {r['status']}: {r['note']}" for r in ws.get("rules", [])]
    return "\n".join(lines) + "\n"


@dataclass
class Shown:
    plan: dict | None
    render: dict | None
    grade: dict | None


def show(conn, episode_code: str, module: str) -> Shown:
    episode_id = conn.execute("SELECT id FROM episodes WHERE episode_code = %s", (episode_code,)).fetchone()[0]
    rows = {step: _latest(conn, episode_id, module, step) for step in ("plan", "render", "grade")}
    return Shown(*(r[2] if r else None for r in (rows["plan"], rows["render"], rows["grade"])))
