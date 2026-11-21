"""Live research (Agent 1) against the database with fake Claude and Firecrawl transports:
research -> blocked for the editor -> editor confirms/rejects first-hand -> verified brief."""
import pytest

psycopg = pytest.importorskip("psycopg")

CODE = "CS-030"   # not used by the fixture trace or the scheduler test


def fake_gather(sites, **kw):
    from app.adapters.deep_research import SearchRun, WebSource

    return SearchRun(sources=[WebSource("S1", "Wikipedia", "https://en.wikipedia.org/wiki/Spider-Man_(2002_film)",
                                        "Wikipedia: Spider-Man (2002 film)", "",
                                        "In the hallway Flash Thompson swings at Peter, who dodges every punch.")],
                     calls=5)


class FakeClaude:
    calls = 0

    def __init__(self, *a, **k):
        pass

    def structured(self, **kw):
        from app.adapters.models import StructuredResult, Usage

        FakeClaude.calls += 1
        claim = {
            "statement": "Peter dodges Flash's punches.", "kind": "observation",
            "screen": {"release_or_cut": "theatrical cut", "scene_locator": "hallway fight"},
            "comic": {"title": "Amazing Fantasy", "issue": "15", "continuity": "Earth-616",
                      "scene_locator": "Peter tests his powers"},
            "screen_shows": "Peter dodges punches", "comic_shows": "Peter tests his powers",
            "findings": [{"source_id": "S1", "excerpt": "Flash Thompson swings at Peter, who dodges every punch",
                          "source_type": "secondary", "relation": "supports"}],
            "gap": "Watch the clip for the dodge.",
        }
        second = dict(claim, statement="Flash is in the comic scene.")
        return StructuredResult({"claims": [claim, second], "supported_comparison": "Both show new reflexes.",
                                 "observations": [], "interpretations": [], "lesson_note": "ok"},
                                Usage(12000, 1500, 0.039), "claude-sonnet-5-5", "tool_use")


class FakeScriptClaude:
    prompts: list[str] = []

    def __init__(self, *a, **k):
        pass

    def structured(self, **kw):
        from app.adapters.models import StructuredResult, Usage

        FakeScriptClaude.prompts.append(kw.get("user", ""))

        c = ["CS-030-C01"]

        def panel(line=None, pose="none", claims=(), labels=()):
            return {"kristen_line": line, "kristen_pose": pose, "claim_ids": list(claims),
                    "source_labels": list(labels), "illustration_direction": "art", "framing": "9:16",
                    "hold_seconds": 2, "captions": [], "transition": "cut"}

        def beat(p, a, b, vo, claims=()):
            return {"panel": p, "start": a, "end": b, "voiceover": vo, "claim_ids": list(claims),
                    "evidence_locator": None, "graphic_instructions": "art", "layout": "full", "captions": [],
                    "transition": None}

        draft = {"format_id": "F02", "format_reason": "r", "target_duration": 25, "hook": "h", "payoff": "p",
                 "title_options": ["A", "B"],
                 "panels": [panel("Why?", "walking_toward_camera"), panel(claims=c, labels=["Screen · film"]),
                            panel(claims=c, labels=["Comic · issue"]), panel(claims=c),
                            panel("Because.", "resting_crossed_paws")],
                 "beats": [beat("P1", 0, 3, "Why?"), beat("P2", 3, 9, "He dodges.", c),
                           beat("P3", 9, 15, "The comic differs.", c), beat("P4", 15, 21, "Compare.", c),
                           beat("P5", 21, 25, "Because.")],
                 "evidence": [{"claim_id": "CS-030-C01", "script_line": "He dodges.", "kind": "observation"}],
                 "references_used": [], "lesson_note": "n"}
        return StructuredResult(draft, Usage(20000, 3000, 0.07), "claude-sonnet-5-5", "end_turn")


@pytest.fixture
def env(migrated, first_import, logins, tmp_path, monkeypatch):
    from app.adapters.storage import LocalStore
    from app.config import load_settings
    from app.workers import research

    from app.workers import script

    monkeypatch.setattr(research, "gather_approved", fake_gather)
    monkeypatch.setattr(script, "ClaudeClient", FakeScriptClaude)
    monkeypatch.setattr(research, "ClaudeClient", FakeClaude)
    settings = load_settings({
        "DATABASE_URL": migrated, "APP_ENV": "test", "STORAGE_BACKEND": "local",
        "LOCAL_STORAGE_ROOT": str(tmp_path / "store"), "VAULT_PATH": str(tmp_path / "vault"),
        "RENDER_TMP_DIR": str(tmp_path / "render"), "LEASE_SECONDS": "60",
        "ANTHROPIC_API_KEY": "sk-test",
    })
    store = LocalStore(settings.local_storage_root, settings.max_upload_bytes)
    return settings, store, lambda login: (lambda: psycopg.connect(logins[login], autocommit=True))


def _research_job(conn):
    return conn.execute("""SELECT j.id, j.status, j.blocked_owner, j.blocked_detail FROM jobs j
                           JOIN episodes e ON e.id = j.episode_id
                           WHERE e.episode_code = %s AND j.stage = 'research'""", (CODE,)).fetchone()


def test_live_research_needs_first_hand_confirmation(env):
    from app.control import research as rc
    from app.workers.base import run_until_idle
    from app.workers.research import ResearchHandler
    from app.workers.merchandising import MerchandisingHandler
    from app.workers.script import ScriptHandler

    settings, store, as_login = env
    operator, worker, editor = as_login("operator_t"), as_login("worker_t"), as_login("editor_t")
    only_research = {"research": ResearchHandler()}

    with operator() as conn:
        rc.start_live(conn, CODE)
        with pytest.raises(rc.ResearchCommandError):
            rc.start_live(conn, CODE)          # already started

    # Pass 1: research runs, drafts two claims, and blocks for the editor (never self-verifies).
    assert [c.stage for c in run_until_idle(worker, settings, store, only_research)] == ["research"]
    with worker() as conn:
        job_id, status, owner, detail = _research_job(conn)
        assert (status, owner) == ("blocked", "editor") and "CS-030-C01" in detail
        cb = rc.current_brief(conn, CODE)
        assert cb.status == "needs_research" and cb.live
        calls, cost = conn.execute("SELECT provider_calls, est_cost_usd FROM job_attempts WHERE job_id = %s",
                                   (job_id,)).fetchone()
        assert calls == 5 + 1 and float(cost) == pytest.approx(0.039)
        evidence = conn.execute("SELECT evidence FROM claims WHERE brief_revision_id = %s AND claim_key = %s",
                                (cb.revision_id, "CS-030-C01")).fetchone()[0]
        assert evidence and evidence[0]["excerpt"].startswith("Flash Thompson")
        # Workers cannot record confirmations; only editors can.
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("INSERT INTO research_confirmations (episode_id, brief_revision_id, claim_key, decision, note)"
                         " VALUES (%s, %s, 'CS-030-C02', 'rejected', 'x')", (cb.episode_id, cb.revision_id))
    assert "CS-030-C01" in rc.format_brief(cb, {})

    # Retrying without decisions re-blocks without spending anything.
    with operator() as conn:
        conn.execute("SELECT retry_job(%s, 'operator_t', 1)", (job_id,))
    before = FakeClaude.calls
    run_until_idle(worker, settings, store, only_research)
    assert FakeClaude.calls == before
    with worker() as conn:
        assert _research_job(conn)[1:3] == ("blocked", "editor")

    # Pass 2: the editor confirms C01 and rejects C02; the job re-queues itself.
    with editor() as conn:
        # The fake sources are all one approved site, so the comic side can't be verified from sources.
        with pytest.raises(rc.ResearchCommandError, match="at least 2 approved sites"):
            rc.record_decision(conn, CODE, "CS-030-C01", "confirmed", screen_release="r", screen_start="0:41",
                               screen_shows="dodge", comic_basis="sources")
        cb, open_ = rc.record_decision(conn, CODE, "CS-030-C01", "confirmed", screen_release="Movieclips upload",
                                       screen_start="0:41", screen_end="0:47", screen_shows="Peter dodges",
                                       comic_page="4", comic_panel="2", comic_shows="Peter tests powers", note=None)
        assert open_ == ["CS-030-C02"]
        cb, open_ = rc.record_decision(conn, CODE, "CS-030-C02", "rejected", note="Flash is not in AF #15's scene")
        assert open_ == []
        assert rc.requeue_research(conn, cb, "editor_t") == job_id
        with pytest.raises(psycopg.errors.InsufficientPrivilege):  # decisions can't be edited afterwards
            conn.execute("UPDATE research_confirmations SET note = 'x'")
        who = conn.execute("SELECT DISTINCT confirmed_by FROM research_confirmations").fetchall()
        assert who == [("editor_t",)]

    assert [c.stage for c in run_until_idle(worker, settings, store, only_research)] == ["research"]
    with worker() as conn:
        assert _research_job(conn)[1] == "succeeded"
        cb = rc.current_brief(conn, CODE)
        assert cb.status == "verified"
        assert [c.status.value for c in cb.brief.claims] == ["verified", "unsupported"]
        assert cb.brief.claims[0].screen.timestamp_start == "0:41"
        queued = dict(conn.execute("""SELECT j.stage, j.status FROM jobs j JOIN episodes e ON e.id = j.episode_id
                                      WHERE e.episode_code = %s AND j.stage <> 'research'""", (CODE,)).fetchall())
        assert queued == {"script": "queued", "merchandising": "queued"}

    # A verified episode can't be re-researched by accident.
    with operator() as conn:
        with pytest.raises(rc.ResearchCommandError, match="blocked or exhausted"):
            rc.rerun_research(conn, CODE, "operator_t")

    # Agent 2 writes the live storyboard; stages not built yet block instead of using fixtures,
    # and nothing is left queued.
    from app.workers.render import AnimaticHandler

    run_until_idle(worker, settings, store, {"script": ScriptHandler(), "merchandising": MerchandisingHandler()})
    run_until_idle(worker, settings, store, {"animatic": AnimaticHandler()})
    with worker() as conn:
        rows = conn.execute("""SELECT j.stage, j.status, j.blocked_owner FROM jobs j JOIN episodes e ON e.id = j.episode_id
                               WHERE e.episode_code = %s AND j.stage <> 'research' ORDER BY j.stage""",
                            (CODE,)).fetchall()
        assert rows == [("animatic", "blocked", "operator"), ("merchandising", "blocked", "operator"),
                        ("script", "succeeded", None)]
        sb = conn.execute("""SELECT r.handoff_status, r.content->>'format_id', r.playbook_version
                             FROM episodes e JOIN document_revisions r ON r.id = e.current_storyboard_revision_id
                             WHERE e.episode_code = %s""", (CODE,)).fetchone()
        assert sb[0] == "ready_for_production" and sb[1] == "F02" and sb[2]
        cost = conn.execute("""SELECT a.est_cost_usd FROM job_attempts a JOIN jobs j ON j.id = a.job_id
                               JOIN episodes e ON e.id = j.episode_id
                               WHERE e.episode_code = %s AND j.stage = 'script'""", (CODE,)).fetchone()[0]
        assert float(cost) == pytest.approx(0.07)

    # The editor sends it back with notes: the old animatic job is cancelled, Agent 2 rewrites
    # with the notes in its instructions, and revision 1 stays in history.
    from app.control.storyboards import request_revision

    with worker() as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            request_revision(conn, CODE, "workers can't write editor notes", "worker_t")
    with editor() as conn:
        revision, job, cancelled = request_revision(conn, CODE, "Make Flash's debut the reveal.", "editor_t")
        assert revision == 1 and len(cancelled) == 1
        assert conn.execute("SELECT requested_by FROM storyboard_notes").fetchone() == ("editor_t",)
    run_until_idle(worker, settings, store, {"script": ScriptHandler()})
    assert "EDITOR NOTES" in FakeScriptClaude.prompts[-1] and "Flash's debut" in FakeScriptClaude.prompts[-1]
    with worker() as conn:
        rev, status = conn.execute("""SELECT r.revision, r.handoff_status FROM episodes e JOIN document_revisions r
                                      ON r.id = e.current_storyboard_revision_id WHERE e.episode_code = %s""",
                                   (CODE,)).fetchone()
        assert (rev, status) == (2, "ready_for_production")
        assert conn.execute("SELECT content->>'revision' FROM document_revisions WHERE id = (SELECT "
                            "current_storyboard_revision_id FROM episodes WHERE episode_code = %s)",
                            (CODE,)).fetchone()[0] == "2"
    run_until_idle(worker, settings, store, {"animatic": AnimaticHandler()})
    with worker() as conn:
        anims = conn.execute("""SELECT j.status FROM jobs j JOIN episodes e ON e.id = j.episode_id
                                WHERE e.episode_code = %s AND j.stage = 'animatic' ORDER BY j.id""",
                             (CODE,)).fetchall()
        assert [a[0] for a in anims] == ["cancelled", "blocked"]   # old version cancelled, new one waits
