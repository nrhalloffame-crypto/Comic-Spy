"""Animation course, Phase 2: Gemini watches each approved Pixar in a Box video and writes study notes.

load_catalogue  the Gate 1 lists (data/course/pixar_in_a_box.yaml, m7_host_staging.yaml) into course_videos.
study           (render service, which holds the Vertex key) Gemini watches each video by its public YouTube
                link (Google fetches it; nothing is downloaded) and returns notes in its own words: summary, key
                ideas with timestamps, and what each idea means for Agents 2, 3 and 4. Every viewing is recorded
                with its cost; viewings stop at COURSE_SPEND_LIMIT_USD (all viewings ever). Quoted spans longer
                than 8 words are removed. Core modules first (M1-M6), then the reference topics.
export          notes grouped by module as Markdown under build/course/, for writing the Phase 3 cards.
"""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from app.adapters.http import ProviderError
from app.contracts.references import strip_long_quotes

MODULES = {"M1": "Pipeline overview", "M2": "Storytelling", "M3": "Animation", "M4": "Virtual Cameras",
           "M5": "Sets & Staging", "M6": "Color & Lighting", "M7": "Host on location", "reference": "Reference only"}
ORDER = list(MODULES)
TS = re.compile(r"^\d{1,2}:\d{2}$")


class CourseError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# Notes contract (course_notes/1)
# ---------------------------------------------------------------------------

class _Base(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    @model_validator(mode="before")
    @classmethod
    def _no_long_quotes(cls, data):
        if isinstance(data, dict):
            return {k: strip_long_quotes(v) if isinstance(v, str) else
                    [strip_long_quotes(x) if isinstance(x, str) else x for x in v] if isinstance(v, list) else v
                    for k, v in data.items()}
        return data


class KeyIdea(_Base):
    at: str
    idea: str = Field(min_length=3)
    explanation: str = ""

    @field_validator("at")
    @classmethod
    def _ts(cls, v: str) -> str:
        if not TS.match(v):
            raise ValueError(f"timestamp {v!r} is not m:ss")
        return v


class Applications(_Base):
    agent2_storyboard: list[str] = Field(default_factory=list)
    agent3_render: list[str] = Field(default_factory=list)
    agent4_review: list[str] = Field(default_factory=list)


class Example(_Base):
    at: str
    shows: str

    @field_validator("at")
    @classmethod
    def _ts(cls, v: str) -> str:
        if not TS.match(v):
            raise ValueError(f"timestamp {v!r} is not m:ss")
        return v


class CourseNotes(_Base):
    schema_version: str = "course_notes/1"
    lesson_title: str
    duration_seconds: int = Field(ge=0)
    summary: str = Field(min_length=20)
    key_ideas: list[KeyIdea] = Field(min_length=1, max_length=12)
    for_comic_spy: Applications
    also_fits_modules: list[str] = Field(default_factory=list)
    visual_examples: list[Example] = Field(default_factory=list, max_length=8)

    @field_validator("key_ideas", "visual_examples", mode="before")
    @classmethod
    def _keep_first(cls, v, info):
        # Gemini sometimes gives one or two too many; keep the first ones rather than lose the whole lesson (#120).
        cap = {"key_ideas": 12, "visual_examples": 8}[info.field_name]
        return v[:cap] if isinstance(v, list) else v

    @field_validator("also_fits_modules")
    @classmethod
    def _modules(cls, v: list[str]) -> list[str]:
        return [m for m in v if m in MODULES and m != "reference"]


SHAPE = {
    "lesson_title": "string", "duration_seconds": 0,
    "summary": "3-5 sentences in your own words",
    "key_ideas": [{"at": "m:ss", "idea": "one line", "explanation": "1-2 sentences"}],
    "for_comic_spy": {"agent2_storyboard": ["string"], "agent3_render": ["string"], "agent4_review": ["string"]},
    "also_fits_modules": ["M3"],
    "visual_examples": [{"at": "m:ss", "shows": "what the demo or diagram on screen shows"}],
}

PROMPT = """You are studying one lesson video from {source} so \
that three AI agents at Comic Spy can learn from it. Comic Spy makes 25-40 second vertical (9:16) YouTube Shorts: \
an illustrated narrator, Kristen (a white cat in round glasses and a trench coat), compares a superhero film moment \
with the comic it draws on, in five still illustrated panels (question, screen evidence, comic evidence, comparison \
reveal, payoff). Motion comes from slow camera push-ins, 2.5D parallax between depth layers, short AI-animated \
clips, holds, cuts, arrows and circles, and captions. In panels she isn't drawn in, Kristen walks through the \
scene on all fours like a real cat, narrating like a presenter on location, in an AI video shot made from the \
panel's art and her reference pictures. The students:
- Agent 2 writes the storyboard: framing, shot choice, holds, transitions and motion directions per panel.
- Agent 3 renders: push-in speed and easing, parallax depth, clip motion, timing of holds and cuts.
- Agent 4 reviews the finished cut: is it clear, readable on a phone, well paced, staged so the eye goes to the point?

This lesson: "{title}" ({series} · {topic} · {section}). Course module: {module}.

Watch the whole video, with sound, and write study notes:
- summary: what the lesson teaches, in your own words.
- key_ideas: up to 12 ideas, each with the m:ss where it's taught.
- for_comic_spy: concrete ways each agent should apply the ideas to illustrated vertical Shorts. Be specific \
(what to do, and what it looks like done wrong). Leave a list empty if the lesson doesn't apply to that agent; \
don't force it. 3D math and engineering lessons will often have little or nothing for the agents.
- also_fits_modules: other course modules this lesson informs (M1 pipeline, M2 storytelling, M3 animation, \
M4 virtual cameras, M5 sets and staging, M6 color and lighting, M7 host on location: a narrator walking and \
presenting in the scene).
- Software lessons (After Effects, Character Animator, Maya): the agents don't use these programs. Take the \
animation and staging ideas behind the button clicks, not the steps.
- visual_examples: demos or diagrams on screen worth remembering, with timestamps.

Rules:
- Do NOT transcribe. Paraphrase everything; never quote more than 8 consecutive words of what anyone says.
- Only describe what is actually in this video, with timestamps you can point to.

Answer with one JSON object only, matching this shape:
{shape}"""


PIXAR = ("Pixar", "Khan Academy", "Khan Academy Labs")


def build_prompt(v: dict) -> str:
    pixar = v.get("channel", "Pixar") in PIXAR
    source = ("Pixar in a Box (Pixar Animation Studios and Khan Academy)" if pixar
              else f"a free tutorial by {v['channel']}, chosen for Comic Spy's course")
    return PROMPT.format(title=v["title"], topic=v["topic"], section=v["section"], source=source,
                         series="Pixar in a Box" if pixar else v["channel"],
                         module=f"{v['module']} ({MODULES[v['module']]})", shape=json.dumps(SHAPE, indent=1))


def youtube_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


# ---------------------------------------------------------------------------
# Catalogue
# ---------------------------------------------------------------------------

def _seconds(length: str) -> int:
    parts = [int(p) for p in str(length).split(":")]
    total = 0
    for p in parts:
        total = total * 60 + p
    return total


def read_catalogue(path: Path) -> list[dict]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not str(data.get("status", "")).startswith("approved"):
        raise CourseError(f"{path.name} is not approved (Gate 1); status is {data.get('status')!r}")
    out = []
    for v in data["videos"]:
        if not v.get("id"):
            raise CourseError(f"{path.name}: video {v.get('n')} has no YouTube ID yet")
        out.append({"video_id": v["id"], "n": int(v["n"]), "title": v["title"], "channel": v["channel"],
                    "length_s": _seconds(str(v["length"]).lstrip("~")), "topic": v.get("topic") or v["section"],
                    "section": v["section"], "module": v.get("module") or data["module"]})
    return out


def load_catalogue(conn, path: Path | list[Path]) -> int:
    """Insert videos not yet in course_videos from one or more approved catalogues. Returns how many were added."""
    added = 0
    for v in [x for p in (path if isinstance(path, list) else [path]) for x in read_catalogue(p)]:
        row = conn.execute(
            """INSERT INTO course_videos (video_id, n, title, channel, length_s, topic, section, module)
               VALUES (%(video_id)s, %(n)s, %(title)s, %(channel)s, %(length_s)s, %(topic)s, %(section)s, %(module)s)
               ON CONFLICT (video_id) DO NOTHING RETURNING video_id""", v).fetchone()
        added += bool(row)
    return added


def total_spend(conn) -> float:
    return float(conn.execute("SELECT coalesce(sum(est_cost_usd), 0) FROM course_notes").fetchone()[0])


def videos_to_watch(conn, *, modules: list[str] | None = None, video_ids: list[str] | None = None,
                    redo: bool = False) -> list[dict]:
    rows = conn.execute(
        """SELECT v.video_id, v.n, v.title, v.topic, v.section, v.module, v.length_s,
                  EXISTS (SELECT 1 FROM course_notes c WHERE c.video_id = v.video_id AND c.outcome = 'generated'),
                  v.channel
           FROM course_videos v ORDER BY v.n""").fetchall()
    keys = ("video_id", "n", "title", "topic", "section", "module", "length_s", "done", "channel")
    vids = [dict(zip(keys, r)) for r in rows]
    if video_ids:
        vids = [v for v in vids if v["video_id"] in video_ids]
    if modules:
        vids = [v for v in vids if v["module"] in modules]
    if not redo:
        vids = [v for v in vids if not v["done"]]
    return sorted(vids, key=lambda v: (ORDER.index(v["module"]), v["n"]))


# ---------------------------------------------------------------------------
# Study
# ---------------------------------------------------------------------------

@dataclass
class Viewing:
    video: dict
    notes: CourseNotes | None = None
    cost: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    model: str = ""
    error: str | None = None
    fatal: bool = False
    unwatched: bool = False


# Below this many input tokens Gemini got only the prompt (about 1,000 tokens), not the video: even a 30-second
# video adds about 3,000. Its notes would come from memory (video #190, 2026-11-22), so none are kept.
MIN_VIDEO_TOKENS = 2000


def _watch(gemini, model: str, v: dict) -> Viewing:
    try:
        res = gemini.json_from_video(model, youtube_url(v["video_id"]), build_prompt(v), max_tokens=8192)
    except ProviderError as exc:
        return Viewing(v, cost=exc.cost, model=model, error=str(exc)[:500],
                       fatal=exc.kind in ("auth", "quota") or exc.status == 404)
    view = Viewing(v, cost=res.cost_usd, input_tokens=res.input_tokens, output_tokens=res.output_tokens, model=res.model)
    if res.input_tokens < MIN_VIDEO_TOKENS:
        view.unwatched = True
        view.error = (f"Gemini couldn't load the video ({res.input_tokens} input tokens), so its notes would come "
                      "from memory; none kept")
        return view
    try:
        view.notes = CourseNotes.model_validate(res.data)
    except ValidationError as exc:
        err = exc.errors()[0]
        view.error = f"notes didn't fit course_notes/1: {'.'.join(map(str, err['loc']))}: {err['msg']}"[:500]
    return view


def _record(conn, view: Viewing) -> None:
    conn.execute(
        """INSERT INTO course_notes (video_id, model, notes, input_tokens, output_tokens, est_cost_usd, outcome, error)
           VALUES (%s, %s, %s::jsonb, %s, %s, %s, %s, %s)""",
        (view.video["video_id"], view.model, view.notes.model_dump_json() if view.notes else None, view.input_tokens,
         view.output_tokens, round(view.cost, 6),
         "generated" if view.notes else "unwatched" if view.unwatched else "failed", view.error))


def study(conn, gemini, *, model: str, spend_limit: float, modules: list[str] | None = None,
          video_ids: list[str] | None = None, limit: int | None = None, redo: bool = False, parallel: int = 4,
          progress=None) -> list[Viewing]:
    """Watch videos in batches of `parallel`, recording each viewing as it finishes (the connection should be
    in autocommit so paid requests stay recorded). Stops before a batch that could pass the spend limit."""
    say = progress or (lambda *_: None)
    todo = videos_to_watch(conn, modules=modules, video_ids=video_ids, redo=redo)[:limit]
    done: list[Viewing] = []
    per_minute = 0.0   # observed cost per minute of video, to keep a batch under the limit
    with ThreadPoolExecutor(max_workers=max(1, parallel)) as pool:
        i = 0
        while i < len(todo):
            spent = total_spend(conn)
            batch = todo[i:i + max(1, parallel)]
            guess = per_minute * sum(v["length_s"] for v in batch) / 60 if per_minute else 0.05 * len(batch)
            if spent + guess > spend_limit:
                say(f"stopped: ${spent:.2f} spent on course viewings; the next batch could pass "
                    f"COURSE_SPEND_LIMIT_USD=${spend_limit:.2f}")
                break
            for view in pool.map(lambda v: _watch(gemini, model, v), batch):
                _record(conn, view)
                done.append(view)
                v = view.video
                state = f"FAILED - {view.error}" if view.error else f"{len(view.notes.key_ideas)} ideas"
                say(f"[{len(done)}/{len(todo)}] #{v['n']} {v['module']} {v['title'][:60]}: {state} (~${view.cost:.4f})")
                if view.fatal:
                    raise CourseError(f"stopped: {view.error}")
            watched = [x for x in done if x.notes]
            minutes = sum(x.video["length_s"] for x in watched) / 60
            if minutes:
                per_minute = sum(x.cost for x in watched) / minutes
            i += len(batch)
    return done


# ---------------------------------------------------------------------------
# Status and export
# ---------------------------------------------------------------------------

def status(conn) -> list[tuple]:
    return conn.execute(
        """SELECT v.module, count(*), count(c.video_id), round(sum(v.length_s) / 60.0),
                  (SELECT coalesce(sum(n.est_cost_usd), 0) FROM course_notes n JOIN course_videos w
                   ON w.video_id = n.video_id WHERE w.module = v.module)
           FROM course_videos v LEFT JOIN current_course_notes c ON c.video_id = v.video_id
           GROUP BY v.module ORDER BY v.module""").fetchall()


def notes_markdown(rows: list[dict]) -> str:
    out = []
    for r in rows:
        n = r["notes"]
        out += [f"## #{r['n']} {r['title']}", f"{r['topic']} · {r['section']} · {r['module']} · "
                f"[video]({youtube_url(r['video_id'])})", "", n["summary"], "", "**Key ideas**"]
        out += [f"- {k['at']} {k['idea']}" + (f" — {k['explanation']}" if k.get("explanation") else "")
                for k in n["key_ideas"]]
        apps = n["for_comic_spy"]
        for label, key in (("Agent 2 (storyboard)", "agent2_storyboard"), ("Agent 3 (render)", "agent3_render"),
                           ("Agent 4 (review)", "agent4_review")):
            if apps.get(key):
                out += ["", f"**{label}**"] + [f"- {a}" for a in apps[key]]
        if n.get("also_fits_modules"):
            out += ["", f"Also fits: {', '.join(n['also_fits_modules'])}"]
        if n.get("visual_examples"):
            out += ["", "**On screen**"] + [f"- {e['at']} {e['shows']}" for e in n["visual_examples"]]
        out.append("")
    return "\n".join(out)


def export(conn, folder: Path) -> dict[str, int]:
    """build/course/<module>.md: notes for the module's own videos plus videos that also fit it."""
    rows = conn.execute("SELECT n, video_id, title, topic, section, module, notes FROM current_course_notes "
                        "ORDER BY n").fetchall()
    rows = [dict(zip(("n", "video_id", "title", "topic", "section", "module", "notes"), r)) for r in rows]
    folder.mkdir(parents=True, exist_ok=True)
    counts = {}
    for mod, name in MODULES.items():
        own = [r for r in rows if r["module"] == mod]
        extra = [r for r in rows if r["module"] != mod and mod in (r["notes"].get("also_fits_modules") or [])]
        if not own and not extra:
            continue
        text = [f"# {mod} · {name} — Pixar in a Box study notes", f"{len(own)} lesson videos" +
                (f", plus {len(extra)} from other topics that also fit" if extra else ""), "",
                notes_markdown(own)]
        if extra:
            text += ["# Also relevant (from other topics)", "", notes_markdown(extra)]
        (folder / f"{mod}.md").write_text("\n".join(text), encoding="utf-8")
        counts[mod] = len(own) + len(extra)
    return counts
