"""Animation course, Phase 4: a practice run on an episode for one module (docs/plan/animation_course.md).

plan    (worker service, Claude) Agent 2 is briefed with the module's cards as rules, by ID, and writes a motion
        plan for each panel; it must report on every card (applied / not relevant) in its work summary. If an
        earlier attempt was graded, Agent 4's feedback is part of the brief (the plan's one redo).
render  (render service) Agent 3 re-renders the episode's current storyboard as a preview file with that plan:
        moves aimed at what the plan names (Gemini finds it in the art), eased, waiting and settling (R1), cues
        that settle in (R2), and a Veo clip per panel. Where Kristen isn't drawn, her clip is made from the
        panel's art and her reference poses (reference-to-video) so she walks through the scene; there the clip
        stages the shot (camera holds, no arrows or circles). Reuses the approved panels, depth maps, Kristen's
        narration and the animatic's cue positions.
grade   (render service, Gemini) Agent 4 watches the preview, checks every card, and says whether it is better
        than the current cut; a pass needs 80% of applicable cards AND 'better' or 'clearly better'.
Practice runs never touch the episode's real renders, reviews or approvals.
"""
from __future__ import annotations

import datetime as dt
import json
import re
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
    """A module's cards, after the cards of the modules it builds on (M7 Host on location builds on M3)."""
    path = CARDS_DIR / f"{module}.yaml"
    if not path.is_file():
        raise PracticeError(f"no cards for {module} yet ({path.name})")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return [c for m in data.get("builds_on") or [] for c in load_cards(m)] + data["cards"]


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

from app.workers import comic as cm  # noqa: E402

HOST_ENTRANCES = ("left", "right", "background", "none")
# Kristen's approved reference poses given to Veo with the panel art (Veo takes three images in all).
HOST_POSES = ("reference_portrait", "walking_toward_camera")

BEAT_SCHEMA = {
    "type": "object",
    "properties": {
        "on_words": {"type": "string", "description": "the exact phrase from THIS panel's narration it lands on"},
        "camera": {"type": "string", "enum": list(cm.CAMERAS)},
        "target": {"type": "string", "description": "one thing visible in the panel art the camera goes to, e.g. "
                                                    "\"Flash's fist\"; 'centre' for pull_out, hold or jolt"},
        "strength": {"type": "string", "enum": ["gentle", "medium", "strong"]},
        "effect": {"type": "string", "enum": list(cm.EFFECTS)},
        "sound_word": {"type": "string", "description": "our own comic lettering (e.g. WHAM!), up to 12 letters; "
                                                        "'' for none"},
    },
    "required": ["on_words", "camera", "target", "strength", "effect", "sound_word"],
}
PANEL_SCHEMA = {
    "type": "object",
    "properties": {
        "panel_id": {"type": "string", "enum": ["P1", "P2", "P3", "P4", "P5"]},
        "transition_in": {"type": "string", "enum": list(cm.TRANSITIONS)},
        "beats": {"type": "array", "items": BEAT_SCHEMA, "minItems": 1, "maxItems": 4},
        "characters": {"type": "array", "minItems": 1, "maxItems": 4, "items": {
            "type": "object", "properties": {
                "who": {"type": "string", "description": "a character visible in this panel's art"},
                "motion": {"type": "string", "description": "their natural movement, in story order"}},
            "required": ["who", "motion"]}},
        "clip_seconds": {"type": "integer", "enum": [4, 6, 8]},
        "host": {"type": "object", "description": "Kristen walking through this panel (only where she isn't drawn)",
                 "properties": {
                     "appears": {"type": "boolean"},
                     "enter_from": {"type": "string", "enum": list(HOST_ENTRANCES)},
                     "action": {"type": "string", "description": "what she does while narrating, in story order"},
                     "keep_clear": {"type": "string", "description": "the evidence she must never cover"}},
                 "required": ["appears", "enter_from", "action", "keep_clear"]},
        "feel": {"type": "string", "description": "how the panel should feel, in a few words"},
        "cards_applied": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["panel_id", "transition_in", "beats", "characters", "clip_seconds", "host", "feel",
                 "cards_applied"],
}
PLAN_SCHEMA = {
    "type": "object",
    "properties": {"panels": {"type": "array", "items": PANEL_SCHEMA, "minItems": 5, "maxItems": 5}},
    "required": ["panels"],
}
MAX_SOUND_WORDS = 3

PLAN_SYSTEM = """You are Agent 2, the storyboard writer for Comic Spy, practising the animation course. Comic Spy makes \
vertical Shorts: five still illustrated panels (P1 question, P2 screen evidence, P3 comic evidence, P4 comparison \
reveal, P5 payoff), narrated by Kristen. Turn the Short below into a MOTION COMIC: every scene moves with the \
narration, so it feels like a comic book coming alive.

The current cut moves every panel the same way (a small constant-speed push-in to the centre) and its arrows and \
circles pop on. Yours must look CLEARLY better on a phone: when Kristen names something, the camera goes to it; \
action lands with weight.

For each panel write 1-4 SHOT BEATS, in order, each tied to a phrase Kristen says in THAT panel (copy the words \
exactly from its narration; the beat happens when she says them):
- camera: push_to (zoom in on the target: gentle 15%, medium 28%, strong 45%), pan_to (slide across to the target, \
keeping the zoom), pull_out (back to the whole panel: good after a close-up or for a reveal), hold (no move), or \
jolt (a short impact shake for a hit, a dodge or a surprise; use sparingly);
- target: one thing visible in the panel art the camera goes to (the renderer finds it in the picture); 'centre' for \
pull_out, hold and jolt;
- effect: speed_lines (focus lines rushing in: fast action or a big realisation), impact_burst (a jagged burst: a \
hit or the reveal), or none. Most beats have none: effects only where the action earns them;
- sound_word: our own comic lettering such as WHAM!, WHOOSH!, POW! or ZING! (at most {max_words} in the whole \
Short, up to 12 letters, never words taken from the comic itself); '' for none. A sound word sits on the target, \
so never aim it at a face, and never on the reveal's comparison text.
And a transition_in for each panel: cut, slide_left, slide_up, wipe or iris (P1's is ignored). Vary them with the \
story; don't use the same one everywhere.

CHARACTERS: every panel is animated by Veo from its approved art, so every character moves naturally. For each \
panel list EVERY character visible in its art (who) and their natural movement (motion), in story order and in \
step with the narration: e.g. Peter: "leans back as the fist sweeps past, then straightens with a small smirk"; \
Kristen: "blinks, glances toward the evidence, her tail sways once". Keep it subtle and physical (weight, follow- \
through, settling); no new characters or objects, no talking mouths, faces and glasses stay as drawn. In a stacked \
comparison panel both halves stay in place; only small movement inside each half. clip_seconds: 8 for panels over \
7 s, else 6 (4 only for a very short panel); the clip plays at natural speed and holds its last frame.

KRISTEN ON LOCATION: Kristen (a white cat detective in round glasses and a brown trench coat) walks through every \
panel she isn't drawn in (marked "Kristen not in the art"), narrating like a presenter on location. For those \
panels set host.appears true and write host.action: how she enters (enter_from), where she walks, what she looks \
at or points to as she names it, and where she stops, in step with the narration, e.g. "walks in from the right \
along the bottom edge, glances up at the TV screen as she says 'the movie', points a paw at the punch, stops \
beside it and looks at the viewer". She walks with natural weight (paws plant, tail balances, coat sways); she \
never covers the evidence (host.keep_clear names it) and never talks with her mouth open (the narration is \
separate). Veo makes that panel as a new shot from the panel's art and her reference pictures, so in those panels \
the clip itself stages the shot: every beat's camera is hold, with effect none and no sound word, and the \
panel's arrows and circles are left out. In a stacked comparison she stays at one side, between or below the \
halves. Where Kristen is already drawn, host.appears is false, enter_from none, action and keep_clear ''.

NO NAMES FOR VEO: Veo refuses any prompt that names a copyrighted character, comic or film. In characters (who, \
motion) and host (action, keep_clear) never write a character's name, a comic or film title or a publisher; \
describe people and things by how they look in the art ("the blond teen in the letterman jacket", "the comic \
cover with the spider logo"). Kristen is the only name allowed.

The renderer eases every camera move in and out over the moving picture, holds still between beats, keeps panel \
borders, shows Kristen's lines in comic narration boxes, and keeps the panel's arrows and circles on their subjects.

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
            "kristen_in_art": p.kristen_pose is not None,
            "cues": [c["kind"] + (f" labelled {c['label']!r}" if c.get("label") else "")
                     for c in cues if c["beat_id"] in {b.beat_id for b in beats}],
        })
    return {"id": episode_id, "code": episode_code, "topic": topic, "revision": sb.revision}, panels


def _words(text: str) -> str:
    return " ".join(re.findall(r"[\w'’-]+", (text or "").lower()))


def check_plan(plan: dict, panels: list[dict]) -> list[str]:
    problems = []
    got = [p.get("panel_id") for p in plan.get("panels") or []]
    if sorted(got) != ["P1", "P2", "P3", "P4", "P5"]:
        problems.append(f"plan must cover P1-P5 exactly once; got {got}")
    narration = {p["panel_id"]: _words(p.get("narration", "")) for p in panels}
    in_art = {p["panel_id"]: p.get("kristen_in_art") for p in panels}
    names = protected_names(panels)
    words = 0
    for p in plan.get("panels") or []:
        pid = p.get("panel_id")
        beats = p.get("beats") or []
        if not 1 <= len(beats) <= 4:
            problems.append(f"{pid}: 1-4 shot beats")
        if sum(b.get("effect") not in (None, "none") for b in beats) > 2:
            problems.append(f"{pid}: at most two effects in one panel")
        for b in beats:
            phrase = _words(b.get("on_words", ""))
            if not phrase or phrase not in narration.get(pid, ""):
                problems.append(f"{pid}: on_words {b.get('on_words')!r} isn't in this panel's narration; copy it exactly")
            if b.get("camera") in ("push_to", "pan_to") and str(b.get("target", "")).strip().lower() in UNAIMED:
                problems.append(f"{pid}: {b.get('camera')} needs a target that is visible in the art")
            if b.get("sound_word"):
                words += 1
                if not cm.clean_sound_word(b["sound_word"]):
                    problems.append(f"{pid}: sound word {b['sound_word']!r} must be 2-12 letters")
    for p in plan.get("panels") or []:
        chars = p.get("characters") or []
        if not chars or any(len(str(c.get("motion") or "").strip()) < 15 for c in chars):
            problems.append(f"{p.get('panel_id')}: list every character with a natural movement (a short sentence)")
        if p.get("clip_seconds") not in (4, 6, 8):
            problems.append(f"{p.get('panel_id')}: clip_seconds must be 4, 6 or 8")
        problems += _check_host(p, in_art.get(p.get("panel_id")))
        named = _named(veo_text(p), names)
        if named:
            problems.append(f"{p.get('panel_id')}: Veo refuses named characters and titles; describe "
                            f"{', '.join(named)} by look (e.g. 'the blond teen in the letterman jacket'), never by name")
    if words > MAX_SOUND_WORDS:
        problems.append(f"at most {MAX_SOUND_WORDS} sound words in the Short; got {words}")
    return problems


def _check_host(p: dict, kristen_in_art: bool | None) -> list[str]:
    pid, host = p.get("panel_id"), p.get("host") or {}
    if kristen_in_art is None:      # context from before this check: no host rules
        return []
    if kristen_in_art:
        return [f"{pid}: Kristen is drawn in this panel; host.appears must be false"] if host.get("appears") else []
    out = []
    if not host.get("appears"):
        out.append(f"{pid}: Kristen isn't in the art; she walks through it (host.appears true)")
        return out
    if len(str(host.get("action") or "").strip()) < 30:
        out.append(f"{pid}: host.action must describe her walk and gestures in step with the narration")
    if not str(host.get("keep_clear") or "").strip():
        out.append(f"{pid}: host.keep_clear must name the evidence she never covers")
    for b in p.get("beats") or []:
        if b.get("camera") != "hold" or b.get("effect") not in (None, "none") or b.get("sound_word"):
            out.append(f"{pid}: Kristen's clip stages this panel; every beat is camera hold, effect none, no sound "
                       "word")
            break
    return out


# Veo refuses prompts that name copyrighted characters or titles ("interests of third-party content providers",
# CS-001 2026-11-22). Names come from the narration: capitalised words other than these.
NOT_NAMES = {"Kristen", "The", "This", "That", "These", "Those", "And", "But", "Then", "When", "What", "Why", "How",
             "Who", "Where", "From", "With", "For", "Even", "Here", "There", "Now", "Just", "Yes", "Not", "Its", "His",
             "Her", "Their", "They", "She", "One", "Two", "Three", "Same", "So", "In", "On", "At", "Of", "To", "As"}


def protected_names(panels: list[dict]) -> set[str]:
    words = set()
    for p in panels:
        for w in re.findall(r"[A-Z][\w'-]+", p.get("narration") or ""):
            w = re.sub(r"'s$", "", w)
            if w not in NOT_NAMES and len(w) > 2:
                words.add(w)
    return words


def _named(text: str, names: set[str]) -> list[str]:
    return sorted(n for n in names if re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", text or ""))


def scrub(text: str, names: set[str]) -> str:
    """Last line of defence for older plans: a protected name sent to Veo becomes 'the character'."""
    for n in sorted(names, key=len, reverse=True):
        text = re.sub(rf"(?<![\w-]){re.escape(n)}(?![\w-])", "the character", text)
    return text


def veo_text(panel_plan: dict) -> str:
    host = panel_plan.get("host") or {}
    return " ".join([*(f"{c.get('who', '')} {c.get('motion', '')}" for c in panel_plan.get("characters") or []),
                     host.get("action") or "", host.get("keep_clear") or ""])


def fall_back(plan: dict, panels: set[str]) -> dict:
    """A Kristen panel whose shot failed was planned as holds (the shot was to stage it). Give it gentle camera
    moves instead, to the same targets, so it isn't a still slide."""
    if not panels:
        return plan
    out = []
    for p in plan["panels"]:
        if p["panel_id"] in panels:
            p = {**p, "beats": [{**b, "camera": "push_to", "strength": "gentle"} if b["camera"] == "hold" else b
                                for b in p["beats"]]}
        out.append(p)
    return {**plan, "panels": out}


def host_panels(plan: dict) -> set[str]:
    return {p["panel_id"] for p in plan.get("panels") or [] if (p.get("host") or {}).get("appears")}


def plan_prompt(episode: dict, panels: list[dict], feedback: dict | None, problems: list[str] | None,
                previous: dict | None) -> str:
    parts = [f"Short {episode['code']} (storyboard revision {episode['revision']}): {episode['topic']}", "",
             "PANELS:"]
    for p in panels:
        parts.append(f"- {p['panel_id']} {p['purpose']} · about {p['seconds']}s · "
                     f"{'has depth layers' if p['has_depth_layers'] else 'no depth layers'}\n"
                     f"  Narration: {p['narration']}\n  Art: {p['art']}\n  Framing: {p['framing']}\n"
                     f"  Cues on this panel: {', '.join(p['cues']) or 'none'}"
                     + ("" if p.get("kristen_in_art") is None else
                        f"\n  {'Kristen is drawn in the art' if p['kristen_in_art'] else 'Kristen not in the art'}"))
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
    system = PLAN_SYSTEM.format(cards=cards_text(cards), instructions=INSTRUCTIONS, max_words=MAX_SOUND_WORDS)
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

def comic_from(plan: dict, targets: dict[tuple[str, str], tuple[float, float]]) -> dict[str, cm.ComicPanel]:
    out = {}
    for p in plan["panels"]:
        beats = tuple(cm.ShotBeat(0.0, b["camera"], targets.get((p["panel_id"], b["target"])), b["strength"],
                                  b["effect"], b.get("sound_word", ""), b["on_words"]) for b in p["beats"])
        out[p["panel_id"]] = cm.ComicPanel(beats, p["transition_in"])
    return out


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





VEO_STYLE = ("Animate this exact illustration for a vertical comic-book video. Keep its art style, colours, characters "
             "and composition exactly as they are. The camera holds completely still: no zoom, pan or cut. Add no new "
             "characters, objects or text. Every face, the glasses and any lettering stay exactly as drawn, with no "
             "warping. Movement is natural and subtle, with weight and follow-through, and settles at the end. ")

QA_PROMPT = """This short clip was animated from a comic illustration. Check it like a strict animation supervisor.
Fail it if ANY of these happen: a face or a pair of glasses warps or changes shape; a character changes identity or \
look; lettering or text changes; limbs appear, vanish or bend wrongly; things melt or smear; the camera zooms, pans \
or cuts; new characters or objects appear; the picture flickers.
Return JSON only: {"ok": true or false, "problems": ["what and when, m:ss"]}"""


def veo_prompt(panel_plan: dict) -> str:
    who = " ".join(f"{c['who'].strip()}: {c['motion'].strip().rstrip('.')}." for c in panel_plan["characters"])
    return VEO_STYLE + who


HOST_STYLE = ("A vertical comic-book shot. The first reference image is the scene: recreate it faithfully, in its "
              "exact art style, colours and composition, with the same characters and objects in the same places. "
              "The other reference images are Kristen, a white cat detective with golden eyes, round glasses and a "
              "brown belted trench coat: she must look exactly like them in every frame. She walks on all fours "
              "like a real cat, with natural weight: paws plant, her tail balances, her coat sways. Her mouth stays "
              "closed. The camera holds steady or tracks her slowly; no cuts. No text, letters or logos anywhere. ")

# One more try after a clip fails its check for warping (CS-001: Kristen's face and glasses warped on head turns).
CALMER = ("Every face, eye and pair of glasses stays exactly as in the reference image in every frame. Heads move "
          "very little and slowly; no head turns. ")

HOST_QA_PROMPT = """This short clip should show Kristen, a white cat detective with golden eyes, round glasses and a \
brown belted trench coat, walking through this comic scene: {scene}
Her planned action: {action}
Check it like a strict animation supervisor. Fail it if ANY of these happen: Kristen is missing, looks like a \
different character, or changes look (fur colour, glasses, coat); her legs or paws slide, bend wrongly, appear or \
vanish; her face or glasses warp; she covers {keep_clear}; the scene is not the one described; other characters \
warp or melt; text or letters appear; the shot cuts; the picture flickers.
Return JSON only: {{"ok": true or false, "problems": ["what and when, m:ss"]}}"""


def host_prompt(panel_plan: dict, scene: str = "") -> str:
    """`scene` is unused: the panel's art is the first reference image, and its written description names the
    comic's characters, which Veo refuses."""
    host = panel_plan["host"]
    entrance = {"left": "She walks in from the left. ", "right": "She walks in from the right. ",
                "background": "She walks in from the background toward the viewer. "}.get(host["enter_from"], "")
    others = " ".join(f"{c['who'].strip()}: {c['motion'].strip().rstrip('.')}." for c in panel_plan["characters"]
                      if "kristen" not in c["who"].lower())
    return (HOST_STYLE + entrance
            + f"Kristen: {host['action'].strip().rstrip('.')}. She never covers {host['keep_clear'].strip()}. "
            + others).strip()


def check_clip(gemini, model: str, clip: Path, prompt: str = QA_PROMPT) -> tuple[bool, list[str], float]:
    """Agent 3's look at a clip before it is used: (ok, problems, cost)."""
    res = gemini.json_from_media(model, clip.read_bytes(), "video/mp4", prompt)
    data = res.data if isinstance(res.data, dict) else {}
    problems = [str(x)[:200] for x in (data.get("problems") or [])][:5]
    return bool(data.get("ok")) and not problems, problems, res.cost_usd


def render_practice(conn, store, settings, *, episode_code: str, module: str, out_dir: Path, gemini=None,
                    animate=None, actor: str = "render") -> dict:
    """`gemini` finds each beat's target in the art and checks each clip; `animate` makes the Veo clips (without
    it, or for a clip that fails its check, the panel stays a still picture under the moving camera)."""
    from app.control.clips import make_clips
    from app.control.depth import preview_inputs

    episode_id = conn.execute("SELECT id FROM episodes WHERE episode_code = %s", (episode_code,)).fetchone()[0]
    plan_row = _latest(conn, episode_id, module, "plan")
    if not plan_row:
        raise PracticeError(f"no {module} plan for {episode_code}; run the plan step first")
    plan = plan_row[2]
    if "beats" not in (plan.get("panels") or [{}])[0]:
        raise PracticeError("the newest plan is from the earlier motion format; run the plan step again")
    settings.render_tmp_dir.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=settings.render_tmp_dir, prefix="practice-") as tmpdir:
        tmp = Path(tmpdir)
        sb, panels, _depths, audio, cues = preview_inputs(conn, store, episode_code, tmp)
        cost, notes, targets = 0.0, [], {}
        hosted = host_panels(plan)
        scenes = {p.panel_id: p.illustration_direction for p in sb.panels}
        names = protected_names([{"narration": " ".join(b.voiceover for b in sb.beats if b.panel_id == p.panel_id)}
                                 for p in sb.panels])

        def attempt(pid: str, prompt: str, seconds: int, host: bool, qa: str):
            """One Veo clip, checked. Returns (clip path or None, rejected-by-the-check, note)."""
            nonlocal cost
            made = make_clips(conn, store, animate, env=settings.app_env.value, episode_code=episode_code,
                              panels=[pid], model=settings.video_model, seconds=seconds,
                              usd_per_second=settings.video_usd_per_second, spend_limit=settings.video_spend_limit_usd,
                              actor=actor, prompts={pid: scrub(prompt, names)},
                              references={pid: list(HOST_POSES)} if host else None)
            c = made[0] if made else None
            cost += c.cost if c else 0.0
            if not (c and c.asset_key):
                return None, False, f"clip failed ({c.error if c else 'nothing made'})"
            key = conn.execute("SELECT object_key FROM assets WHERE asset_key = %s", (c.asset_key,)).fetchone()[0]
            clip = store.fetch(key, tmp / f"clip_{pid}_{len(prompt)}_{int(host)}.mp4")
            ok, problems, qa_cost = (check_clip(gemini, settings.reference_model, clip, qa) if gemini
                                     else (True, [], 0.0))
            cost += qa_cost
            if ok:
                return clip, False, "reused clip" if c.reused else "new clip"
            return None, True, f"clip rejected ({'; '.join(problems) or 'failed the check'})"

        clip_files, walked = {}, set()
        for p in plan["panels"]:   # Veo animates each panel; Agent 3 checks each clip before using it
            pid = p["panel_id"]
            if animate is None or not (p.get("characters") or pid in hosted):
                notes.append(f"{pid}: no Veo access; still picture")
                continue
            if pid in hosted:      # Kristen walks through: her shot, then one calmer try if it warps
                qa = HOST_QA_PROMPT.format(scene=scenes[pid], action=p["host"]["action"],
                                           keep_clear=p["host"]["keep_clear"])
                clip, rejected, note = attempt(pid, host_prompt(p), 8, True, qa)
                if rejected:
                    notes.append(f"{pid}: Kristen's shot {note}; trying once more, calmer")
                    clip, _, note = attempt(pid, CALMER + host_prompt(p), 8, True, qa)
                if clip:
                    clip_files[pid] = clip
                    walked.add(pid)
                    notes.append(f"{pid}: Kristen walks through the scene ({note})")
                    continue
                notes.append(f"{pid}: Kristen's shot {note}; the panel falls back to the comic camera")
                others = [c for c in p.get("characters") or [] if "kristen" not in c["who"].lower()]
                if not others:
                    continue
                clip, _, note = attempt(pid, veo_prompt({**p, "characters": others}),
                                        int(p.get("clip_seconds") or 8), False, QA_PROMPT)
            else:
                clip, rejected, note = attempt(pid, veo_prompt(p), int(p.get("clip_seconds") or 8), False, QA_PROMPT)
                if rejected:
                    notes.append(f"{pid}: {note}; trying once more, calmer")
                    clip, _, note = attempt(pid, CALMER + veo_prompt(p), int(p.get("clip_seconds") or 8), False,
                                            QA_PROMPT)
            if clip:
                clip_files[pid] = clip
                notes.append(f"{pid}: characters animated ({note})")
            else:
                notes.append(f"{pid}: {note}; still picture")

        # Kristen's shot is a new picture, so arrows and circles placed on the old art would miss: leave them out
        # there. A panel whose shot failed gets them back, and gentle camera moves in place of its holds.
        walked_beats = {b.beat_id for b in sb.beats if b.panel_id in walked}
        dropped = sum(c.beat_id in walked_beats for c in cues)
        cues = [c for c in cues if c.beat_id not in walked_beats]
        if dropped:
            notes.append(f"{', '.join(sorted(walked))}: {dropped} arrows/circles left out (Kristen's shot)")
        plan = fall_back(plan, hosted - walked)
        for p in plan["panels"]:   # Agent 3 finds what each beat's camera goes to
            if p["panel_id"] in walked:
                continue
            for b in p["beats"]:
                key = (p["panel_id"], b["target"])
                if key in targets or b["target"].strip().lower() in UNAIMED or b["camera"] not in ("push_to", "pan_to"):
                    continue
                if gemini is None:
                    notes.append(f"{key[0]}: no Gemini access; {b['target']!r} not located, camera centred")
                    continue
                found, c = locate_target(gemini, settings.reference_model, panels[key[0]], b["target"])
                cost += c
                if found:
                    targets[key] = found
                else:
                    notes.append(f"{key[0]}: couldn't find {b['target']!r} in the art; camera stays where it is")
        comic = comic_from(plan, targets)
        media, _, checks, tl = lr.render_animatic(settings, sb, panels, audio, cues, tmp, name="practice",
                                                  clips=clip_files, comic=comic)
        if not checks.passed:
            raise PracticeError(f"practice render failed its technical checks: {checks.errors}")
        dest = out_dir / f"practice-{module}-a{plan_row[1]}-{stamp}.mp4"
        shutil.copyfile(media, dest)
    content = {"plan_id": plan_row[0], "file": str(dest), "seconds": round(tl.total, 2),
               "targets": {f"{k[0]}: {k[1]}": v for k, v in targets.items()}, "notes": notes,
               "clips": sorted(clip_files), "host_panels": sorted(hosted), "kristen_walked": sorted(walked),
               "cost": round(cost, 4)}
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
COMPARE_ASK = ("\nThe current cut (not shown) uses the same art and narration; it moves every panel with a small "
               "constant-speed push-in to the centre (4%, 8% on the reveal), its characters are still pictures, its "
               "arrows and circles pop on and off, and its captions are plain subtitles. As a viewer on a phone would, is the practice cut clearly "
               "better, better, the same, or worse than that? 'same' if a casual viewer wouldn't notice the "
               "difference. List what improved and what got worse.\n")

# The owner's goal for this run, graded like cards.
COMIC_CHECKS = [
    {"id": "COMIC-1", "title": "Every scene moves with the narration",
     "check": "In every panel, when Kristen names something the camera goes to it, on her words."},
    {"id": "COMIC-2", "title": "It feels like a comic book",
     "check": "Borders, transitions, narration boxes and effects make it read as a comic coming alive."},
    {"id": "COMIC-3", "title": "Effects never cover what matters",
     "check": "Sound words, bursts and speed lines never cover a face, a narration box, a label or the reveal."},
    {"id": "COMIC-4", "title": "Every character moves naturally",
     "check": "Characters breathe, blink, gesture or act with weight and follow-through; nothing warps or melts."},
]
# Added when the plan has Kristen walking through panels (owner's goal, 2026-11-22).
HOST_CHECK = {"id": "COMIC-5", "title": "Kristen walks through the scene, narrating",
              "check": "In every panel she isn't drawn in, Kristen walks in and looks or points at what she names, "
                       "on her words; she walks like a real cat with weight; she looks the same in every panel and "
                       "as in P1 and P5; she never covers the evidence."}


def comic_checks(plan: dict) -> list[dict]:
    return COMIC_CHECKS + ([HOST_CHECK] if host_panels(plan) else [])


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
    plan_text = "\n".join(
        f"- {p['panel_id']} ({p['transition_in']} in): " + "; ".join(
            f"on \"{b['on_words']}\" {b['camera']} {b['target']}" + (f" + {b['effect']}" if b['effect'] != 'none' else "")
            + (f" + {b['sound_word']}" if b.get('sound_word') else "") for b in p["beats"])
        + (f"; Kristen: {p['host']['action']}" if (p.get("host") or {}).get("appears") else "")
        for p in plan["panels"])
    checks = comic_checks(plan)
    extra = "\n\n".join(f"[{c['id']}] {c['title']}\nAgent 4 checks: {c['check']}" for c in checks)
    prompt = GRADE_PROMPT.format(what=WHAT_SINGLE, plan=plan_text, cards=cards_text(cards) + "\n\n" + extra,
                                 compare=COMPARE_ASK)
    res = gemini.json_from_media(settings.reference_model, watch.read_bytes(), "video/mp4", prompt)
    grade = parse_grade(res.data, [c["id"] for c in cards] + [c["id"] for c in checks], compared)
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
    titles = {c["id"]: c["title"] for c in cards + COMIC_CHECKS + [HOST_CHECK]}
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
    lines += ["", "## Agent 2's shot list", "| Panel | In | Beats | Feel |", "| --- | --- | --- | --- |"]
    for p in plan["panels"]:
        beats = "<br>".join(f"\"{b['on_words']}\": {b['camera']} {b['target']}"
                            + (f", {b['effect']}" if b["effect"] != "none" else "")
                            + (f", {b['sound_word']}" if b.get("sound_word") else "") for b in p["beats"])
        lines.append(f"| {p['panel_id']} | {p['transition_in']} | {beats} | {p['feel']} |")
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
