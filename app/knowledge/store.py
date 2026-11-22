"""Index and search the production knowledge (migration 0017).

sync() rebuilds the searchable passages from their sources:
  rules    the Format Playbook, the plan docs in KNOWLEDGE_DOCS, the composition rules, approved lessons
  context  episode summaries in the vault, editor notes and defects, agents' work summaries
A passage whose text is unchanged keeps its row and its embedding, so a re-sync only pays for what changed.
With an embedder (render service, Vertex key) it also stores each passage's meaning vector and one search
vector per episode and briefed stage; without one, search is keyword-only.

search() ranks passages two ways, by keyword (Postgres full-text) and by meaning (pgvector cosine), and
merges the two lists with reciprocal-rank fusion. Approved lessons fill the first half of the rule slots.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from app.config import REPO_ROOT
from app.knowledge.chunking import STAGE_GROUPS, STAGE_TO_GROUP, Passage, split_markdown
from app.knowledge.embed import Embedder, to_pg

BRIEFED_STAGES = ("research", "script", "editorial_final")
RRF_K = 60
CANDIDATES = 25

STAGE_PURPOSE = {
    "research": "Agent 1 research and fact checking: find the screen moment and the comic evidence, verify "
                "what the comparison supports, cite sources",
    "script": "Agent 2 script and storyboard: choose the format, write Kristen's narration, plan the five "
              "panels, framing, captions, timing and reference techniques",
    "editorial_final": "Agent 4 editorial review of the final cut: facts, captions, pacing, cues, copied "
                       "material, reconstruction tags, rights",
}


@dataclass(frozen=True)
class Source:
    kind: str
    source_key: str
    passage: Passage
    is_rule: bool
    episode_id: int | None = None


@dataclass
class SyncReport:
    added: int = 0
    changed: int = 0
    removed: int = 0
    unchanged: int = 0
    embedded: int = 0
    queries: int = 0
    cost_usd: float = 0.0
    by_kind: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class Hit:
    ref: str
    kind: str
    heading: str
    body: str
    is_rule: bool
    score: float


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------

def _doc_prefix(path: Path) -> str:
    return {"ai_production_workflow": "workflow", "content_formatting_guide": "content-guide",
            "implementation_guide": "build-guide"}.get(path.stem, re.sub(r"[^a-z0-9]+", "-", path.stem.lower()))


def rule_sources(settings) -> list[Source]:
    from app.composition import COMPOSITION_RULES

    out = [Source("playbook", "FORMAT_PLAYBOOK.md", p, True)
           for p in split_markdown(settings.playbook_path.read_text(encoding="utf-8"), "playbook")]
    for rel in [d.strip() for d in settings.knowledge_docs.split(",") if d.strip()]:
        path = (REPO_ROOT / rel)
        if not path.is_file():
            raise FileNotFoundError(f"KNOWLEDGE_DOCS lists {rel}, which isn't in the image")
        out += [Source("doc", rel, p, True) for p in split_markdown(path.read_text(encoding="utf-8"), _doc_prefix(path))]
    out.append(Source("doc", "app/composition.py", Passage(
        "composition:rules", "Composition rules for every panel", COMPOSITION_RULES.strip(),
        STAGE_GROUPS["script"] + STAGE_GROUPS["production"] + STAGE_GROUPS["editorial"]), True))
    return out


def lesson_sources(conn) -> list[Source]:
    rows = conn.execute("SELECT ref, text, stages, evidence, episode_id FROM current_lessons "
                        "WHERE status = 'approved' ORDER BY id").fetchall()
    out = []
    for ref, text, stages, evidence, episode_id in rows:
        body = text if not evidence else f"{text}\n\nEvidence: {evidence}"
        out.append(Source("lesson", ref, Passage(ref, f"Lesson {ref}", body, tuple(stages or ())), True, episode_id))
    return out


def episode_sources(conn, vault: Path) -> list[Source]:
    out = []
    folder = vault / "episodes"
    if not folder.is_dir():
        return out
    codes = dict(conn.execute("SELECT episode_code, id FROM episodes").fetchall())
    for f in sorted(folder.glob("*.md")):   # _fixtures/ is a subfolder, so fixture notes are skipped
        code = f.stem
        text = re.sub(r"^---\n.*?\n---\n", "", f.read_text(encoding="utf-8"), flags=re.DOTALL).strip()
        if text:
            out.append(Source("episode", f"vault/episodes/{f.name}",
                              Passage(f"episode:{code}", f"Episode summary {code}", text[:3000]), False,
                              codes.get(code)))
    return out


def note_sources(conn) -> list[Source]:
    """Editor notes and review defects: what went wrong before and what fixed it."""
    out: list[Source] = []
    q = conn.execute
    for nid, ep, code, note in q("""SELECT n.id, e.id, e.episode_code, n.note FROM storyboard_notes n
                                    JOIN episodes e ON e.id = n.episode_id ORDER BY n.id""").fetchall():
        out.append(Source("editor_note", code, Passage(f"note:storyboard-{nid}", f"Editor storyboard note on {code}",
                                                       note, STAGE_GROUPS["script"]), False, ep))
    for rid, ep, code, stage, kind, owner, defect, change, beat in q(
            """SELECT v.id, e.id, e.episode_code, v.stage, v.reviewer_kind, v.next_owner, v.defect,
                      v.required_change, v.beat_id
               FROM reviews v JOIN renders r ON r.id = v.render_id JOIN episodes e ON e.id = r.episode_id
               WHERE v.decision <> 'pass' ORDER BY v.id""").fetchall():
        group = {"research": "research", "script": "script"}.get(owner, "production")
        who = "Editor" if kind == "human" else "Agent 4"
        out.append(Source("editor_note", code, Passage(
            f"note:review-{rid}", f"{who} {stage} review defect on {code}{' ' + beat if beat else ''}",
            f"Defect: {defect}\nRequired change: {change}", STAGE_GROUPS[group] + STAGE_GROUPS["editorial"]),
            False, ep))
    for cid, ep, code, claim, note in q(
            """SELECT c.id, e.id, e.episode_code, c.claim_key, c.note FROM research_confirmations c
               JOIN episodes e ON e.id = c.episode_id WHERE c.decision = 'rejected' ORDER BY c.id""").fetchall():
        out.append(Source("editor_note", code, Passage(f"note:research-{cid}",
                                                       f"Editor rejected research claim {claim} on {code}", note,
                                                       STAGE_GROUPS["research"]), False, ep))
    for pid, ep, code, panel, note in q(
            """SELECT p.id, e.id, e.episode_code, p.panel_id, p.decision_note FROM panel_images p
               JOIN episodes e ON e.id = p.episode_id
               WHERE p.status = 'rejected' AND p.decision_note IS NOT NULL ORDER BY p.id""").fetchall():
        out.append(Source("editor_note", code, Passage(f"note:image-{pid}", f"Editor rejected {panel} art on {code}",
                                                       note, STAGE_GROUPS["production"] + STAGE_GROUPS["script"]),
                          False, ep))
    return out


def course_sources(conn) -> list[Source]:
    """Pixar in a Box study notes: reference context for the agents a lesson applies to (never rules).
    A lesson with nothing for any agent (3D math) stays searchable with `cs knowledge ask` but out of briefings."""
    out = []
    groups = {"agent2_storyboard": "script", "agent3_render": "production", "agent4_review": "editorial"}
    for n, vid, title, topic, module, notes in conn.execute(
            "SELECT n, video_id, title, topic, module, notes FROM current_course_notes ORDER BY n").fetchall():
        apps = notes.get("for_comic_spy") or {}
        stages: tuple[str, ...] = ()
        lines = [notes.get("summary", "")]
        for key, group in groups.items():
            if apps.get(key):
                stages += STAGE_GROUPS[group]
                lines.append(f"{key.split('_')[0].replace('agent', 'Agent ')}: " + " ".join(apps[key]))
        lines.append("Key ideas: " + "; ".join(f"{k['at']} {k['idea']}" for k in notes.get("key_ideas") or []))
        out.append(Source("course_note", f"course/{vid}", Passage(
            f"course:{vid}", f"Pixar in a Box #{n} · {topic} · {title} ({module})", "\n".join(lines)[:3000],
            stages or ("course_reference",)), False))
    return out


def summary_text(row: dict) -> str:
    parts = [f"What I did: {row['what_i_did']}"]
    for label, key in (("Key decisions", "key_decisions"), ("Problems and fixes", "problems_fixes"),
                       ("Open issues", "open_issues")):
        items = row.get(key) or []
        if items:
            parts.append(f"{label}: " + "; ".join(items))
    if row.get("lesson_proposed"):
        parts.append(f"Lesson proposed: {row['lesson_proposed']}")
    return "\n".join(parts)


def summary_sources(conn) -> list[Source]:
    out = []
    for sid, ep, code, stage, outcome, what, dec, prob, lesson, issues in conn.execute(
            """SELECT s.id, s.episode_id, e.episode_code, s.stage, s.outcome, s.what_i_did, s.key_decisions,
                      s.problems_fixes, s.lesson_proposed, s.open_issues
               FROM job_summaries s JOIN episodes e ON e.id = s.episode_id
               WHERE e.live ORDER BY s.id  -- fixture runs are plumbing, not experience""").fetchall():
        body = summary_text({"what_i_did": what, "key_decisions": dec, "problems_fixes": prob,
                             "lesson_proposed": lesson, "open_issues": issues})
        out.append(Source("work_summary", code, Passage(f"summary:{sid}", f"{stage} work summary on {code} ({outcome})",
                                                        body, (stage,)), False, ep))
    return out


# ---------------------------------------------------------------------------
# Sync
# ---------------------------------------------------------------------------

def query_text(stage: str, ep: dict) -> str:
    return (f"{STAGE_PURPOSE.get(stage, stage)}. Episode {ep['code']}: {ep['publisher']} · {ep['character']}. "
            f"Topic: {ep['topic']}. Film: {ep.get('film') or ''}.")


def _episodes(conn) -> list[dict]:
    rows = conn.execute("""SELECT e.id, e.episode_code, e.publisher, e.character, e.topic, c.film
                           FROM episodes e LEFT JOIN source_clips c ON c.id = e.source_clip_id
                           ORDER BY e.id""").fetchall()
    return [dict(zip(("id", "code", "publisher", "character", "topic", "film"), r)) for r in rows]


def sync(conn, settings, embedder: Embedder | None = None, *, progress=None) -> SyncReport:
    """Bring knowledge_chunks (and, with an embedder, knowledge_queries) up to date. One transaction for the
    passages; embeddings are written as they're made so an interrupted sync resumes where it stopped."""
    say = progress or (lambda *_: None)
    sources = (rule_sources(settings) + lesson_sources(conn) + episode_sources(conn, settings.vault_path)
               + note_sources(conn) + summary_sources(conn) + course_sources(conn))
    want = {s.passage.ref: s for s in sources}
    if len(want) != len(sources):
        dupes = sorted({s.passage.ref for s in sources if sum(t.passage.ref == s.passage.ref for t in sources) > 1})
        raise ValueError(f"duplicate knowledge refs: {dupes[:5]}")
    rep = SyncReport()
    for s in sources:
        rep.by_kind[s.kind] = rep.by_kind.get(s.kind, 0) + 1
    with conn.transaction():
        have = {ref: sha for ref, sha in conn.execute("SELECT ref, source_sha256 FROM knowledge_chunks").fetchall()}
        gone = [r for r in have if r not in want]
        if gone:
            conn.execute("DELETE FROM knowledge_chunks WHERE ref = ANY(%s)", (gone,))
        rep.removed = len(gone)
        for ref, s in want.items():
            p = s.passage
            if ref not in have:
                conn.execute(
                    """INSERT INTO knowledge_chunks (source_kind, source_key, ref, heading, body, stages, episode_id,
                                                     is_rule, source_sha256)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                    (s.kind, s.source_key, ref, p.heading, p.body, list(p.stages), s.episode_id, s.is_rule, p.sha256))
                rep.added += 1
            elif have[ref] != p.sha256:
                conn.execute(
                    """UPDATE knowledge_chunks SET source_kind = %s, source_key = %s, heading = %s, body = %s,
                              stages = %s, episode_id = %s, is_rule = %s, source_sha256 = %s, embedding = NULL,
                              embed_model = NULL, synced_at = now() WHERE ref = %s""",
                    (s.kind, s.source_key, p.heading, p.body, list(p.stages), s.episode_id, s.is_rule, p.sha256, ref))
                rep.changed += 1
            else:
                rep.unchanged += 1
    say(f"passages: {rep.added} added, {rep.changed} changed, {rep.removed} removed, {rep.unchanged} unchanged")
    if embedder is None:
        return rep

    todo = conn.execute("""SELECT id, heading, body FROM knowledge_chunks
                           WHERE embed_model IS DISTINCT FROM %s ORDER BY id""", (embedder.model,)).fetchall()
    for i, (cid, heading, body) in enumerate(todo, 1):
        vec = embedder.embed(f"{heading}\n{body}", query=False)
        conn.execute("UPDATE knowledge_chunks SET embedding = %s::vector, embed_model = %s WHERE id = %s",
                     (to_pg(vec), embedder.model, cid))
        rep.embedded += 1
        if i % 50 == 0:
            say(f"embedded {i}/{len(todo)} passages")
    have_q = {(e, s): (sha, m) for e, s, sha, m in conn.execute(
        "SELECT episode_id, stage, query_sha256, embed_model FROM knowledge_queries").fetchall()}
    eps = _episodes(conn)
    for i, ep in enumerate(eps, 1):
        for stage in BRIEFED_STAGES:
            text = query_text(stage, ep)
            sha = hashlib.sha256(text.encode()).hexdigest()
            if have_q.get((ep["id"], stage)) == (sha, embedder.model):
                continue
            vec = embedder.embed(text, query=True)
            conn.execute(
                """INSERT INTO knowledge_queries (episode_id, stage, query_text, query_sha256, embed_model, embedding)
                   VALUES (%s, %s, %s, %s, %s, %s::vector)
                   ON CONFLICT (episode_id, stage) DO UPDATE SET query_text = EXCLUDED.query_text,
                       query_sha256 = EXCLUDED.query_sha256, embed_model = EXCLUDED.embed_model,
                       embedding = EXCLUDED.embedding, synced_at = now()""",
                (ep["id"], stage, text, sha, embedder.model, to_pg(vec)))
            rep.queries += 1
        if i % 25 == 0:
            say(f"search vectors: {i}/{len(eps)} episodes")
    rep.cost_usd = round(getattr(embedder, "cost_usd", 0.0), 6)
    say(f"embedded {rep.embedded} passages and {rep.queries} episode searches (~${rep.cost_usd:.4f})")
    return rep


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------

def or_query(text: str) -> str | None:
    """Words joined with | for to_tsquery (any word may match; ranking rewards more)."""
    words, seen = [], set()
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        if len(w) >= 3 and w not in seen:
            seen.add(w)
            words.append(w)
    return " | ".join(words[:40]) or None


def fuse(*ranked: list[str], k: int = RRF_K) -> dict[str, float]:
    """Reciprocal-rank fusion: each list adds 1/(k + rank) to an item's score."""
    scores: dict[str, float] = {}
    for lst in ranked:
        for rank, ref in enumerate(lst, 1):
            scores[ref] = scores.get(ref, 0.0) + 1.0 / (k + rank)
    return scores


GROUPS = {   # each group is ranked on its own, so a few approved lessons never get drowned out by the playbook
    "lessons": "is_rule AND source_kind = 'lesson'",
    "house": "is_rule AND source_kind <> 'lesson'",
    "context": "NOT is_rule",
}


def _ranked(conn, where: str, stage: str, tsq: str | None, query_vec: str | None, embed_model: str | None,
            exclude_episode: int | None) -> tuple[list[str], list[str]]:
    base = f"({where}) AND (cardinality(stages) = 0 OR %s = ANY(stages))"
    params: list = [stage]
    if exclude_episode is not None:   # an episode's own history is in its handoff; its editor notes still count
        base += " AND (episode_id IS DISTINCT FROM %s OR source_kind = 'editor_note')"
        params.append(exclude_episode)
    keyword: list[str] = []
    if tsq:
        keyword = [r for (r,) in conn.execute(
            f"""SELECT ref FROM knowledge_chunks, to_tsquery('english', %s) q
                WHERE tsv @@ q AND {base} ORDER BY ts_rank_cd(tsv, q) DESC, ref LIMIT {CANDIDATES}""",
            [tsq, *params]).fetchall()]
    meaning: list[str] = []
    if query_vec is not None and embed_model:
        meaning = [r for (r,) in conn.execute(
            f"""SELECT ref FROM knowledge_chunks WHERE embed_model = %s AND {base}
                ORDER BY embedding <=> %s::vector, ref LIMIT {CANDIDATES}""",
            [embed_model, *params, query_vec]).fetchall()]
    return keyword, meaning


def search(conn, stage: str, text: str, *, query_vec: str | None = None, embed_model: str | None = None,
           rules: int = 6, context: int = 4, exclude_episode: int | None = None) -> tuple[list[Hit], str]:
    """(hits, mode). Approved lessons fill the first half of the rule slots (more if house rules run short),
    house rules the rest, then context passages. mode: hybrid (keyword + meaning), keyword, or none."""
    tsq = or_query(text)
    fused: dict[str, list[tuple[float, str]]] = {}
    used_meaning = used_any = False
    for group, where in GROUPS.items():
        keyword, meaning = _ranked(conn, where, stage, tsq, query_vec, embed_model,
                                   exclude_episode if group == "context" else None)   # rules always apply
        used_meaning |= bool(meaning)
        used_any |= bool(keyword or meaning)
        scores = fuse(keyword, meaning)
        fused[group] = sorted(((sc, ref) for ref, sc in scores.items()), key=lambda x: (-x[0], x[1]))
    if not used_any:
        return [], "none"
    n_lessons = min(len(fused["lessons"]), max(rules - rules // 2, rules - len(fused["house"])))
    picked = fused["lessons"][:n_lessons] + fused["house"][:rules - n_lessons] + fused["context"][:context]
    rows = {r[0]: r for r in conn.execute(
        "SELECT ref, source_kind, heading, body, is_rule FROM knowledge_chunks WHERE ref = ANY(%s)",
        ([ref for _, ref in picked],)).fetchall()}
    hits = [Hit(ref, rows[ref][1], rows[ref][2], rows[ref][3], rows[ref][4], round(sc, 5))
            for sc, ref in picked if ref in rows]
    return hits, "hybrid" if used_meaning else "keyword"


def stats(conn) -> list[tuple]:
    return conn.execute("""SELECT source_kind, count(*), count(embedding), bool_or(is_rule)
                           FROM knowledge_chunks GROUP BY source_kind ORDER BY source_kind""").fetchall()


def group_of(stage: str) -> str:
    return STAGE_TO_GROUP.get(stage, stage)


def dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)
