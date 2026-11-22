"""Animation course, Phase 4: a practice run on an episode for one module (docs/plan/animation_course.md).

plan    (worker service, Claude) Agent 2 is briefed with the module's cards as rules, by ID, and writes a motion
        plan for each panel; it must report on every card (applied / not relevant) in its work summary. If an
        earlier attempt was graded, Agent 4's feedback is part of the brief (the plan's one redo).
render  (render service) Agent 3 re-renders the episode's current storyboard as a preview file with that plan:
        moves aimed at what the plan names (Gemini finds it in the art), eased, waiting and settling (R1), cues
        that settle in (R2), and up to two Veo clips the plan asks for. Reuses the approved panels, depth maps,
        Kristen's narration and the animatic's cue positions.
grade   (render service, Gemini) Agent 4 watches the preview, checks every card, and says whether it is better
        than the current cut; a pass needs 80% of applicable cards AND 'better' or 'clearly better'.
Practice runs never touch the episode's real renders, reviews or approvals.
"""
from __future__ import annotations

import datetime as dt
import json
import shutil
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
        "target": {"type": "string",
                   "description": "what an aimed push_in ends on (or pull_out starts on): one thing visible in the "
                                  "panel art, e.g. \"Flash's fist\"; 'centre' for an unaimed move"},
        "clip_direction": {"type": "string", "description": "for move=clip only: the Veo motion direction; else ''"},
        "clip_seconds": {"type": "integer", "enum": [0, 4, 6, 8]},
        "line_of_action": {"type": "string", "description": "the panel's direction of force, or 'none'"},
        "feel": {"type": "string", "description": "how the move should feel, in a few words"},
        "cards_applied": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["panel_id", "move", "strength", "direction", "ease", "still_beat_s", "settle_s", "cue_style",
                 "target", "clip_direction", "clip_seconds", "line_of_action", "feel", "cards_applied"],
}
PLAN_SCHEMA = {
    "type": "object",
    "properties": {"panels": {"type": "array", "items": PANEL_SCHEMA, "minItems": 5, "maxItems": 5}},
    "required": ["panels"],
}

MAX_CLIPS = 2

PLAN_SYSTEM = """You are Agent 2, the storyboard writer for Comic Spy, practising the animation course. Comic Spy makes \
vertical Shorts: five still illustrated panels (P1 question, P2 screen evidence, P3 comic evidence, P4 comparison \
reveal, P5 payoff) brought to life by camera motion, narrated by Kristen. Write the MOTION PLAN for each panel of \
the Short below.

The current cut moves every panel the same way: a small constant-speed push-in to the centre (4%, 8% on the reveal), \
and its arrows and circles pop on. Your plan must look CLEARLY better on a phone, not just follow the rules: the \
camera should travel to what the narration is about, and the important moments should feel alive.

The renderer can do, per panel:
- move: push_in (zoom in; aimed when `target` names something, otherwise to the centre), pull_out (start close on \
the target, then reveal the whole panel: good for a reveal), parallax (depth layers move apart; ONLY for panels \
marked 'has depth layers'), hold (no move), or clip (Veo animates the panel art into real motion: at most \
{max_clips} panels in this run, each about $0.50; best where real movement tells the story, such as an action or \
a reaction);
- target: one thing visible in the panel art that an aimed push_in ends on or a pull_out starts on (the renderer \
finds it in the picture); 'centre' when the move isn't aimed;
- strength: gentle | medium | strong (aimed moves zoom 15% / 25% / 40%; unaimed 3% / 6% / 10%); direction: left | \
right | up | down | none (drift for unaimed moves and parallax); ease: ease_in_out | ease_out | linear (linear only \
for mechanical motion);
- still_beat_s: seconds still before the move (0-1); settle_s: seconds still after it, before the cut (0.2-2). The \
move always gets at least 40% of the panel;
- cue_style for the panel's arrows and circles: snap (quick arrival, one small overshoot) or draw (slower ease-in);
- for move=clip: clip_direction (what moves: small and specific, at most one secondary motion, ending near the \
opening pose; faces, glasses and lettering stay exactly as drawn) and clip_seconds 4, 6 or 8 (shorter is safer; \
the clip is slowed to fill the panel). Other moves: clip_direction '' and clip_seconds 0.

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
    clips = [p for p in plan.get("panels") or [] if p.get("move") == "clip"]
    if len(clips) > MAX_CLIPS:
        problems.append(f"at most {MAX_CLIPS} clip panels in a practice run; got {len(clips)}")
    for p in plan.get("panels") or []:
        pid = p.get("panel_id")
        if p.get("move") == "clip":
            if p.get("clip_seconds") not in (4, 6, 8):
                problems.append(f"{pid}: clip_seconds must be 4, 6 or 8")
            if len(str(p.get("clip_direction") or "").strip()) < 15:
                problems.append(f"{pid}: describe the clip's motion in clip_direction")
        elif p.get("clip_seconds") not in (0, None):
            problems.append(f"{pid}: clip_seconds must be 0 unless move is clip")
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
    system = PLAN_SYSTEM.format(cards=cards_text(cards), instructions=INSTRUCTIONS, max_clips=MAX_CLIPS)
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

def motions_from(plan: dict, targets: dict[str, tuple[float, float]] | None = None) -> dict[str, lr.Motion]:
    return {p["panel_id"]: lr.Motion(move=p["move"], strength=p["strength"], direction=p["direction"],
                                     ease=p["ease"], still_beat=float(p["still_beat_s"]),
                                     settle=float(p["settle_s"]), cue_style=p["cue_style"],
                                     target=(targets or {}).get(p["panel_id"]))
            for p in plan["panels"]}


UNAIMED = {"", "centre", "center", "none", "the centre", "the center"}

TARGET_PROMPT = """Find this in the picture: {target}
Return JSON only: {{"found": true or false, "box": [x, y, width, height]}} with the box as fractions (0-1) of the \
picture's width and height, x and y its top-left corner. found=false if it isn't clearly visible."""


def locate_target(gemini, model: str, image: Path, target: str) -> tuple[tuple[float, float] | None, float]:
    """(centre of the target as fractions, cost). None when Gemini can't find it."""
    mime = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}.get(image.suffix, "image/png")
    res = gemini.json_from_image(model, image.read_bytes(), mime, TARGET_PROMPT.format(target=target))
    box = res.data.get("box") if isinstance(res.data, dict) else None
    if not res.data.get("found") or not isinstance(box, list) or len(box) != 4:
        return None, res.cost_usd
    try:
        x, y, w, h = (float(v) for v in box)
    except (TypeError, ValueError):
        return None, res.cost_usd
    cx, cy = x + w / 2, y + h / 2
    if not (0 <= cx <= 1 and 0 <= cy <= 1):
        return None, res.cost_usd
    return (round(cx, 4), round(cy, 4)), res.cost_usd


CLIP_RULES = (" End close to the opening pose. Keep every face, the glasses and any lettering exactly as drawn; "
              "no warping. At most one small secondary motion, which settles before the end.")


def render_practice(conn, store, settings, *, episode_code: str, module: str, out_dir: Path, gemini=None,
                    animate=None, actor: str = "render") -> dict:
    """`gemini` finds aimed-move targets; `animate` makes the plan's Veo clips (both optional: without them the
    moves are centred and clip panels fall back to an aimed push-in)."""
    from app.control.clips import STYLE, make_clips
    from app.control.depth import preview_inputs

    episode_id = conn.execute("SELECT id FROM episodes WHERE episode_code = %s", (episode_code,)).fetchone()[0]
    plan_row = _latest(conn, episode_id, module, "plan")
    if not plan_row:
        raise PracticeError(f"no {module} motion plan for {episode_code}; run the plan step first")
    plan = plan_row[2]
    settings.render_tmp_dir.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%d-%H%M%S")
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=settings.render_tmp_dir, prefix="practice-") as tmpdir:
        tmp = Path(tmpdir)
        sb, panels, depths, audio, cues = preview_inputs(conn, store, episode_code, tmp)
        cost, notes, targets, clip_files = 0.0, [], {}, {}
        by_pid = {p["panel_id"]: p for p in plan["panels"]}
        for pid, p in by_pid.items():   # Agent 3 finds what each aimed move travels to
            if p["move"] in ("push_in", "pull_out", "clip") and p["target"].strip().lower() not in UNAIMED and gemini:
                found, c = locate_target(gemini, settings.reference_model, panels[pid], p["target"])
                cost += c
                if found:
                    targets[pid] = found
                else:
                    notes.append(f"{pid}: couldn't find {p['target']!r} in the art; move centred")
        for pid, p in by_pid.items():   # and makes the Veo clips the plan asks for
            if p["move"] != "clip":
                continue
            if animate is None:
                notes.append(f"{pid}: no Veo access; aimed push-in instead of a clip")
                continue
            made = make_clips(conn, store, animate, env=settings.app_env.value, episode_code=episode_code,
                              panels=[pid], model=settings.video_model, seconds=int(p["clip_seconds"]),
                              usd_per_second=settings.video_usd_per_second, spend_limit=settings.video_spend_limit_usd,
                              actor=actor, prompts={pid: f"{STYLE} {p['clip_direction'].strip()}{CLIP_RULES}"})
            c = made[0] if made else None
            cost += c.cost if c else 0.0
            if c and c.asset_key:
                key = conn.execute("SELECT object_key FROM assets WHERE asset_key = %s", (c.asset_key,)).fetchone()[0]
                clip_files[pid] = store.fetch(key, tmp / f"clip_{pid}.mp4")
                notes.append(f"{pid}: Veo clip {'reused' if c.reused else 'made'}")
            else:
                notes.append(f"{pid}: clip failed ({c.error if c else 'nothing made'}); aimed push-in instead")
        motions = motions_from(plan, targets)
        for pid, p in by_pid.items():
            if p["move"] == "clip" and pid not in clip_files:   # fallback keeps the panel moving toward its point
                m = motions[pid]
                motions[pid] = lr.Motion("push_in", "medium", "none", m.ease, m.still_beat, m.settle, m.cue_style,
                                         m.target)
        use_depth = {pid: d for pid, d in depths.items() if motions.get(pid) and motions[pid].move == "parallax"}
        media, _, checks, tl = lr.render_animatic(settings, sb, panels, audio, cues, tmp, name="practice",
                                                  depths=use_depth, clips=clip_files, motions=motions)
        if not checks.passed:
            raise PracticeError(f"practice render failed its technical checks: {checks.errors}")
        dest = out_dir / f"practice-{module}-a{plan_row[1]}-{stamp}.mp4"
        shutil.copyfile(media, dest)
    content = {"plan_id": plan_row[0], "file": str(dest), "seconds": round(tl.total, 2),
               "motions": {pid: vars(m) for pid, m in motions.items()}, "clips": sorted(clip_files),
               "targets": targets, "notes": notes, "cost": round(cost, 4)}
    conn.execute("""INSERT INTO course_practice (episode_id, module, step, attempt, content, est_cost_usd)
                    VALUES (%s, %s, 'render', %s, %s::jsonb, %s)""",
                 (episode_id, module, plan_row[1], json.dumps(content), round(cost, 6)))
    return content


# ---------------------------------------------------------------------------
# Grade (Agent 4)
# ---------------------------------------------------------------------------

GRADE_PROMPT = """You are Agent 4, the reviewer for Comic Spy, grading a practice render from the animation course. \
{what}
The storyboard writer planned this motion for each panel:
{plan}

Check the PRACTICE cut against every course card below. For each card answer pass, fail or not_applicable (only \
when the video has nothing the card is about), with a one-sentence note and the m:ss where you saw it (null if not \
applicable). Judge what is on screen, not the plan. Be strict: a card passes only if a viewer would notice it done \
well.

{cards}
{compare}
Return JSON only:
{{"cards": [{{"id": "C-M3-01", "status": "pass" | "fail" | "not_applicable", "note": "string", "at": "m:ss" or null}}],
  "improvement": "clearly_better" | "better" | "same" | "worse",
  "what_improved": ["string"], "what_got_worse": ["string"],
  "summary": "two sentences on how the motion feels overall",
  "top_fixes": ["the most important changes, at most three"]}}
Give one entry for EVERY card ID. Don't invent problems."""

WHAT_SINGLE = "Watch the attached vertical Short (with sound): the practice cut."
COMPARE_ASK = ("\nThe current cut (not shown) uses the same art, narration and captions; it moves every panel with a "
               "small constant-speed push-in to the centre (4%, 8% on the reveal), and its arrows and circles pop on "
               "and off. As a viewer on a phone would, is the practice cut clearly better, better, the same, or worse "
               "than that? 'same' if a casual viewer wouldn't notice the difference. List what improved and what got "
               "worse.\n")


IMPROVEMENTS = ("clearly_better", "better", "same", "worse")


def parse_grade(data: dict, rule_ids: list[str], compared: bool = False) -> dict:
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
    improvement = data.get("improvement") if data.get("improvement") in IMPROVEMENTS else ("same" if compared else None)
    good = score >= 0.8 and (not compared or improvement in ("clearly_better", "better"))
    return {"cards": cards, "passed": passed, "graded": len(graded), "score": score,
            "result": "pass" if good else "redo", "improvement": improvement,
            "what_improved": [str(x)[:300] for x in (data.get("what_improved") or [])][:5],
            "what_got_worse": [str(x)[:300] for x in (data.get("what_got_worse") or [])][:5],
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
    compared, watch = True, media
    plan = conn.execute("SELECT content FROM course_practice WHERE id = %s",
                        (render_row[2]["plan_id"],)).fetchone()[0]
    plan_text = "\n".join(f"- {p['panel_id']}: {p['move']} {p['strength']} toward {p.get('target', 'centre')}, "
                          f"{p['ease']}, still {p['still_beat_s']}s then settle {p['settle_s']}s, cues "
                          f"{p['cue_style']}; {p['feel']}" for p in plan["panels"])
    prompt = GRADE_PROMPT.format(what=WHAT_SINGLE, plan=plan_text, cards=cards_text(cards), compare=COMPARE_ASK)
    res = gemini.json_from_media(settings.reference_model, watch.read_bytes(), "video/mp4", prompt)
    grade = parse_grade(res.data, [c["id"] for c in cards], compared)
    grade.update(render_id=render_row[0], file=str(media))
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
             f"({grade['passed']}/{grade['graded']} cards"
             + (f", {grade['improvement'].replace('_', ' ')} than the current cut" if grade.get("improvement") else "")
             + ")", "", grade["summary"], ""]
    if grade.get("what_improved") or grade.get("what_got_worse"):
        lines += ["**Better than the current cut:** " + ("; ".join(grade["what_improved"]) or "nothing"),
                  "", "**Worse:** " + ("; ".join(grade["what_got_worse"]) or "nothing"), ""]
    lines += [
             "| Card | Result | Note | At |", "| --- | --- | --- | --- |"]
    lines += [f"| {c['id']} {titles.get(c['id'], '')} | {mark[c['status']]} | {c['note']} | {c['at'] or ''} |"
              for c in grade["cards"]]
    if grade["top_fixes"]:
        lines += ["", "**Top fixes**"] + [f"- {f}" for f in grade["top_fixes"]]
    lines += ["", "## Agent 2's motion plan", "| Panel | Move | Still / settle | Cues | Feel |",
              "| --- | --- | --- | --- | --- |"]
    lines += [f"| {p['panel_id']} | {p['move']} {p['strength']} → {p.get('target', 'centre')} ({p['ease']}) | "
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
