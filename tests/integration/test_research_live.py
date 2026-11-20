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


@pytest.fixture
def env(migrated, first_import, logins, tmp_path, monkeypatch):
    from app.adapters.storage import LocalStore
    from app.config import load_settings
    from app.workers import research

    monkeypatch.setattr(research, "gather_approved", fake_gather)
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

    # A live episode never falls back to fixture output downstream (and nothing is left queued).
    run_until_idle(worker, settings, store, {"script": ScriptHandler(), "merchandising": MerchandisingHandler()})
    with worker() as conn:
        rows = conn.execute("""SELECT j.stage, j.status, j.blocked_owner FROM jobs j JOIN episodes e ON e.id = j.episode_id
                               WHERE e.episode_code = %s AND j.stage <> 'research' ORDER BY j.stage""",
                            (CODE,)).fetchall()
        assert rows == [("merchandising", "blocked", "operator"), ("script", "blocked", "operator")]
