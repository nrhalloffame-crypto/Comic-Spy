"""Production knowledge against PostgreSQL + pgvector (migration 0017).

The plan's retrieval check: seed the case where a side-by-side reveal was unreadable on a phone and stacked
panels fixed it. Only after the editor approves the lesson is it indexed; a fresh session briefing a later
storyboard gets it as a rule, and the briefing is recorded against the job attempt.
"""
import pytest

psycopg = pytest.importorskip("psycopg")

LESSON = "A side-by-side reveal was unreadable on a phone; stacking the two panels top and bottom fixed it."


@pytest.fixture
def env(migrated, first_import, logins, tmp_path):
    from app.config import load_settings

    settings = load_settings({"DATABASE_URL": migrated, "APP_ENV": "test", "STORAGE_BACKEND": "local",
                              "LOCAL_STORAGE_ROOT": str(tmp_path / "store"), "VAULT_PATH": str(tmp_path / "vault")})
    return settings, lambda login: (lambda: psycopg.connect(logins[login], autocommit=True))


def _episode(conn, code):
    return conn.execute("SELECT id FROM episodes WHERE episode_code = %s", (code,)).fetchone()[0]


def test_lessons_need_approval_then_reach_briefings_by_meaning(env):
    from app.control.lessons import (
        LessonError,
        add,
        decide,
        get_lesson,
        list_lessons,
        write_vault,
    )
    from app.knowledge.brief import build_briefing
    from app.knowledge.embed import HashEmbedder
    from app.knowledge.store import search, sync

    settings, as_login = env
    operator, worker, editor = as_login("operator_t"), as_login("worker_t"), as_login("editor_t")
    emb = HashEmbedder()
    with psycopg.connect(settings.database_url, autocommit=True) as conn:   # the index is rebuildable: start empty
        conn.execute("DELETE FROM knowledge_chunks")
        conn.execute("DELETE FROM knowledge_queries")

    with editor() as conn:
        ref = add(conn, LESSON, ["script"], evidence="P4 comparison reveal, phone review", episode="CS-050")
        assert get_lesson(conn, ref)["status"] == "draft"

    # Indexing: the playbook, the workflow doc and the composition rules are rules; drafts are not indexed.
    with operator() as conn:
        rep = sync(conn, settings, emb)
        assert rep.added > 20 and rep.by_kind["playbook"] > 10 and rep.by_kind["doc"] > 10
        assert "lesson" not in rep.by_kind
        assert rep.queries == 3 * conn.execute("SELECT count(*) FROM episodes").fetchone()[0]
        again = sync(conn, settings, emb)                       # unchanged text costs nothing
        assert (again.added, again.changed, again.embedded, again.queries) == (0, 0, 0, 0)
        hits, mode = search(conn, "script", "stacked panels phone reveal")
        assert mode == "keyword" and all(h.kind != "lesson" for h in hits)

    # Only an editor can approve; the worker that proposed lessons cannot.
    with worker() as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
        decide(conn, ref, "approved")
    with editor() as conn:
        with pytest.raises(LessonError, match="--note"):
            decide(conn, ref, "rejected")
        approved = decide(conn, ref, "approved", text=LESSON + " Use it for every F04 reveal.")
        assert approved["status"] == "approved" and approved["decided_by"] == "editor_t"
        assert approved["proposed_text"] == LESSON          # the original wording is kept
        assert write_vault(conn, settings.vault_path) >= 1
    note = (settings.vault_path / "lessons" / f"{ref}.md").read_text()
    assert "status: approved" in note and "## As proposed" in note

    with operator() as conn:
        rep = sync(conn, settings, emb)
        assert rep.by_kind["lesson"] == 1 and rep.added == 1 and rep.embedded == 1

    # A fresh session briefs a later storyboard by meaning (different words), records what it was told.
    later = None
    with worker() as conn:
        later = _episode(conn, "CS-051")
        b = build_briefing(conn, settings, "script", later,
                           extra="two pictures next to each other are hard to read on a small screen")
    assert b.error is None and b.mode == "hybrid"
    assert b.rule_ids[0] == ref, b.rule_ids
    assert any(r.startswith(("playbook:", "workflow:", "composition:")) for r in b.rule_ids)
    lesson_hit = b.rules[0]
    assert "stacking the two panels" in lesson_hit.body and "Evidence: P4 comparison reveal" in lesson_hit.body
    assert "[" + ref + "] (approved lesson)" in b.text()
    with operator() as conn:                                   # traceable to its episode
        assert conn.execute("SELECT e.episode_code FROM current_lessons l JOIN episodes e ON e.id = l.episode_id "
                            "WHERE l.ref = %s", (ref,)).fetchone() == ("CS-050",)

    # Lessons only reach the stages they're for.
    with worker() as conn:
        research = build_briefing(conn, settings, "research", later, extra="stacked panels phone reveal")
    assert ref not in research.rule_ids

    # Retired lessons leave the next briefing; history stays.
    with editor() as conn:
        decide(conn, ref, "retired", note="superseded by the F04 template")
        assert [r["ref"] for r in list_lessons(conn, "retired")] == [ref]
    with operator() as conn:
        assert sync(conn, settings, emb).removed == 1
    with worker() as conn:
        assert ref not in build_briefing(conn, settings, "script", later, extra=LESSON).rule_ids
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("DELETE FROM lesson_decisions")


def test_summaries_and_briefing_records_are_permanent(env):
    from app.knowledge.record import record_summary

    settings, as_login = env
    with psycopg.connect(settings.database_url, autocommit=True) as conn:   # owner: a stand-in finished attempt
        ep = _episode(conn, "CS-052")
        job = conn.execute("""INSERT INTO jobs (episode_id, stage, status, attempt_count) VALUES (%s, 'script',
                              'succeeded', 1) RETURNING id""", (ep,)).fetchone()[0]
        attempt = conn.execute("""INSERT INTO job_attempts (job_id, attempt_no, claim_token, worker_id, worker_version,
                                  outcome) VALUES (%s, 1, gen_random_uuid(), 't', 't', 'succeeded') RETURNING id""",
                               (job,)).fetchone()[0]
    with as_login("worker_t")() as conn:
        summary = {"what_i_did": "Wrote it.", "key_decisions": ["F04"], "problems_fixes": ["ran long; cut beat 3"],
                   "rules": [{"id": "playbook:choose-the-format", "status": "applied", "note": "picked F04"}],
                   "lesson_proposed": "Cut the weakest beat first when the draft runs long.", "open_issues": []}
        sid = record_summary(conn, attempt_id=attempt, episode_id=ep, stage="script", outcome="succeeded",
                             author="agent", summary=summary)
        assert sid > 0
        assert record_summary(conn, attempt_id=attempt, episode_id=ep, stage="script", outcome="succeeded",
                              author="agent", summary=summary) == 0          # one summary per attempt
        stages, evidence, status = conn.execute(
            "SELECT stages, evidence, status FROM current_lessons WHERE job_attempt_id = %s", (attempt,)).fetchone()
        assert stages == ["script"] and evidence == "ran long; cut beat 3" and status == "draft"
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE job_summaries SET what_i_did = 'x' WHERE id = %s", (sid,))
    with psycopg.connect(settings.database_url, autocommit=True) as conn:   # not even the owner can rewrite one
        with pytest.raises(psycopg.errors.IntegrityConstraintViolation, match="immutable"):
            conn.execute("UPDATE job_summaries SET what_i_did = 'x' WHERE id = %s", (sid,))
