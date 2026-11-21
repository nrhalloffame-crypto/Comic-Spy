"""Reference Library: study the inspiration Shorts and review the moments they yield.

study    (render service, which holds the Vertex key) Gemini watches each CS-REF Short listed in the
         Format Playbook and returns a style guide plus timestamped technique moments.
list     anyone: what's proposed, approved or rejected.
approve  editor: moments enter Agent 2's lookup.
reject   editor: with a reason.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from app.adapters.http import ProviderError
from app.contracts.references import Moment, StudyResult


class ReferenceError(RuntimeError):
    pass


@dataclass(frozen=True)
class RefSource:
    source_id: str
    url: str


def playbook_sources(playbook: Path) -> list[RefSource]:
    rows = re.findall(r"^\|\s*(CS-REF-\d{2})\s*\|\s*\[[^\]]*\]\((https?://[^)\s]+)\)", playbook.read_text(), re.M)
    seen, out = set(), []
    for sid, url in rows:
        if sid not in seen:
            seen.add(sid)
            out.append(RefSource(sid, url))
    return out


def playbook_formats(playbook: Path) -> str:
    text = playbook.read_text()
    parts = re.split(r"^## (F0\d · [^\n]+)\n", text, flags=re.M)
    out = []
    for i in range(1, len(parts) - 1, 2):
        body = parts[i + 1].split("\n## ")[0].strip()
        out.append(f"{parts[i]}\n{body[:900]}")
    return "\n\n".join(out)


STUDY_PROMPT = """You are studying a YouTube Short as an editing reference for Comic Spy, a channel of 25-second \
vertical Shorts where an illustrated narrator (Kristen) compares a superhero film moment with the comic it \
draws on, in five panels: question, screen evidence, comic evidence, comparison reveal, payoff.

Watch the whole Short, with sound. Record HOW it is made, not what it says:
- style_guide: how the hook works in the first seconds, narration pace (rough words per second and \
sentence length), caption style, music and sound effects, the beat structure with timestamps, how it ends, \
what Comic Spy could borrow and what it should avoid.
- moments: up to 8 timestamped moments that show a reusable editing technique. For each: start and end \
(m:ss), which Comic Spy formats it fits (F01-F05 below), the evidence type (quick motion, small prop, \
before-and-after change, multiple details, story implication, release difference, or another short label), \
the setup and the reveal, the cue (arrow, circle, zoom, freeze, replay, text label, sound hit) and where it \
appears, about how long the edit holds, the technique in one sentence, and when it helps.

Rules:
- Do NOT transcribe. Paraphrase everything; never quote more than 8 consecutive words of the narration \
or on-screen text.
- Only describe what you actually see and hear in this video, with timestamps you can point to. If \
you're unsure of a timestamp, leave the moment out.
- Leave a format out if no moment fits it.

Comic Spy formats:
{formats}

Answer with one JSON object only, matching this shape:
{shape}"""

SHAPE = {
    "video_title": "string",
    "duration_seconds": 0,
    "style_guide": {
        "hook_seconds": 0, "hook_pattern": "string", "narration_pace": "string", "sentence_style": "string",
        "caption_style": "string", "sound": "string",
        "structure": [{"start": "0:00", "end": "0:03", "purpose": "string"}],
        "ending_pattern": "string", "borrow": ["string"], "avoid": ["string"]},
    "moments": [{"start": "0:00", "end": "0:00", "format_ids": ["F01"], "evidence_type": "string",
                 "setup": "string", "reveal": "string", "cue": "string", "hold_timing": "string",
                 "technique": "string", "when_it_helps": "string"}],
}


@dataclass
class StudyOutcome:
    source_id: str
    moments: int = 0
    cost: float = 0.0
    error: str | None = None


def study(conn, gemini, *, model: str, playbook: Path, only: list[str] | None, max_cost: float) -> list[StudyOutcome]:
    sources = [s for s in playbook_sources(playbook) if not only or s.source_id in only]
    if not sources:
        raise ReferenceError("no CS-REF sources found in the Format Playbook" + (f" matching {only}" if only else ""))
    prompt = STUDY_PROMPT.format(formats=playbook_formats(playbook), shape=json.dumps(SHAPE, indent=1))
    spent, outcomes = 0.0, []
    for src in sources:
        if spent >= max_cost:
            outcomes.append(StudyOutcome(src.source_id, error=f"skipped: run reached REFERENCE_MAX_COST_USD={max_cost}"))
            continue
        try:
            res = gemini.json_from_video(model, src.url, prompt)
        except ProviderError as exc:
            spent += exc.cost
            if exc.kind in ("auth", "quota"):
                raise
            if exc.status == 404:
                raise ReferenceError(f"Gemini model {model!r} isn't available to this project (Google may have "
                                     "retired it); set REFERENCE_MODEL in .env to a current model") from None
            outcomes.append(StudyOutcome(src.source_id, cost=exc.cost, error=str(exc)))
            continue
        spent += res.cost_usd
        try:
            result = StudyResult.model_validate(res.data)
        except ValidationError:
            # keep the valid moments; drop malformed ones rather than the whole study
            raw = dict(res.data)
            good = []
            for m in raw.get("moments") or []:
                try:
                    good.append(Moment.model_validate(m))
                except ValidationError:
                    pass
            raw["moments"] = [g.model_dump() for g in good]
            try:
                result = StudyResult.model_validate(raw)
            except ValidationError as exc:
                outcomes.append(StudyOutcome(src.source_id, cost=res.cost_usd,
                                             error=f"answer didn't fit reference_study/1: {exc.errors()[0]['msg']}"))
                continue
        outcomes.append(StudyOutcome(src.source_id, len(result.moments), res.cost_usd))
        _store(conn, src, res, result)
    return outcomes


def _store(conn, src: RefSource, res, result: StudyResult) -> None:
    guide_id = conn.execute(
        """INSERT INTO reference_guides (source_id, source_url, model, input_tokens, output_tokens, est_cost_usd, guide)
           VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb) RETURNING id""",
        (src.source_id, src.url, res.model, res.input_tokens, res.output_tokens, res.cost_usd,
         result.model_dump_json(exclude={"moments"}))).fetchone()[0]
    last = conn.execute("SELECT max(substring(ref_id FROM '-M([0-9]+)$')::int) FROM reference_moments "
                        "WHERE source_id = %s", (src.source_id,)).fetchone()[0] or 0
    for n, m in enumerate(result.moments, start=last + 1):
        conn.execute(
            """INSERT INTO reference_moments (ref_id, source_id, source_url, guide_id, start_ts, end_ts, format_ids,
                   evidence_type, setup, reveal, cue, hold_timing, technique, when_it_helps)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (f"{src.source_id}-M{n:02d}", src.source_id, src.url, guide_id, m.start, m.end, list(m.format_ids),
             m.evidence_type, m.setup, m.reveal, m.cue, m.hold_timing, m.technique, m.when_it_helps))


def list_moments(conn, status: str | None = None, source: str | None = None) -> list[dict]:
    q = ("SELECT ref_id, status, start_ts, end_ts, format_ids, evidence_type, technique, setup, reveal, cue, "
         "hold_timing, when_it_helps, decided_by, decision_note, source_url FROM reference_moments WHERE true")
    args: list = []
    if status:
        q += " AND status = %s"
        args.append(status)
    if source:
        q += " AND source_id = %s"
        args.append(source)
    cols = ("ref_id", "status", "start", "end", "formats", "evidence_type", "technique", "setup", "reveal", "cue",
            "hold", "when", "decided_by", "note", "url")
    return [dict(zip(cols, r)) for r in conn.execute(q + " ORDER BY ref_id", args).fetchall()]


def latest_guides(conn) -> list[dict]:
    rows = conn.execute("SELECT DISTINCT ON (source_id) source_id, source_url, guide, est_cost_usd, created_at "
                        "FROM reference_guides ORDER BY source_id, id DESC").fetchall()
    return [dict(zip(("source_id", "url", "guide", "cost", "created_at"), r)) for r in rows]


def decide(conn, ref_ids: list[str], decision: str, note: str | None = None) -> list[str]:
    if decision == "rejected" and not note:
        raise ReferenceError("a rejection needs --note")
    done = []
    for rid in ref_ids:
        row = conn.execute("SELECT status FROM reference_moments WHERE ref_id = %s", (rid,)).fetchone()
        if row is None:
            raise ReferenceError(f"unknown moment {rid}")
        if row[0] != "proposed":
            raise ReferenceError(f"{rid} was already {row[0]}")
        conn.execute("UPDATE reference_moments SET status = %s, decision_note = %s WHERE ref_id = %s",
                     (decision, note, rid))
        done.append(rid)
    return done


def proposed_ids(conn, source: str | None = None) -> list[str]:
    return [m["ref_id"] for m in list_moments(conn, "proposed", source)]
