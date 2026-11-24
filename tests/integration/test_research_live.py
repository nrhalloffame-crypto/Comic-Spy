"""Live research (Agent 1) against the database with fake Claude and Firecrawl transports:
research -> blocked for the editor -> editor confirms/rejects first-hand -> verified brief."""
import json
import re
import struct
import zlib

import pytest

RULE_LINE = re.compile(r"^\[([^\]]+)\] \((?:approved lesson|house rule)\)", re.M)


def fake_summary(briefed: str | None, lesson: str | None = None) -> dict:
    """A complete work summary that reports on every rule ID found in the agent's instructions."""
    return {"what_i_did": "Did the job as briefed.", "key_decisions": ["followed the brief"],
            "problems_and_fixes": [], "open_issues": [], "lesson_proposed": lesson,
            "rules": [{"id": r, "status": "applied", "note": "followed it"} for r in RULE_LINE.findall(briefed or "")]}


def solid_png(w=90, h=160, rgb=(70, 90, 140)) -> bytes:
    """A real (decodable) PNG without Pillow."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))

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
                                 "observations": [], "interpretations": [],
                                 "work_summary": fake_summary(kw.get("system"))},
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
                 "title_options": ["What did Bruce Wayne learn from Ducard?", "Bruce Wayne trained his mind first"],
                 "panels": [panel("Why?", "walking_toward_camera"), panel(claims=c, labels=["Screen · film"]),
                            panel(claims=c, labels=["Comic · issue"]), panel(claims=c),
                            panel("Because.", "resting_crossed_paws")],
                 "beats": [beat("P1", 0, 3, "Why?"), beat("P2", 3, 9, "He dodges.", c),
                           beat("P3", 9, 15, "The comic differs.", c), beat("P4", 15, 21, "Compare.", c),
                           beat("P5", 21, 25, "Because.")],
                 "evidence": [{"claim_id": "CS-030-C01", "script_line": "He dodges.", "kind": "observation"}],
                 "references_used": [],
                 "work_summary": fake_summary(kw.get("system"), "Open on the dodge; the hook reads faster.")}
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


def test_live_research_needs_first_hand_confirmation(env, tmp_path):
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

    # Agent 3 draws the panels (fake Gemini): Kristen's references go along, every request is recorded
    # with its cost, editors decide, and the spend guard and attempt cap stop further requests.
    from app.adapters.http import ProviderError
    from app.adapters.vertex import ImagePrices, ImageResult
    from app.config import REPO_ROOT
    from app.control import images as im
    from app.control.seed import KRISTEN_CLEARANCE, _register, kristen_asset_key

    with psycopg.connect(settings.database_url, autocommit=True) as conn:  # schema owner seeds Kristen
        for pose in ("reference_portrait", "walking_toward_camera", "resting_crossed_paws"):
            _register(conn, store, settings, REPO_ROOT / "tests" / "fixtures" / "kristen" / f"{pose}.png", "kristen",
                      kristen_asset_key(pose), "kristen_reference", "image/png",
                      {"origin": "kristen_reference", "created_by": "content_formatting_guide"},
                      KRISTEN_CLEARANCE, "ci")

    class Gem:
        def __init__(self, fail_on=()):
            self.calls, self.fail_on = [], set(fail_on)

        def generate_image(self, model, prompt, refs, *, prices, aspect_ratio, image_size):
            self.calls.append((prompt, len(refs), aspect_ratio))
            if re.search(r"panel (P\d)", prompt).group(1) in self.fail_on:
                raise ProviderError("vertex", "request", "Gemini returned no image (SAFETY)", cost=0.001)
            return ImageResult(solid_png(), "image/png", 3500, 1120, 0.069, model, "")

    prices = ImagePrices(0.5, 3.0, 60.0)
    kw = dict(env="test", model="gemini-3.1-flash-image", size="1K", prices=prices, actor="render_t")
    render = as_login("render_t")
    gem = Gem(fail_on={"P3"})
    with render() as conn:
        out = im.generate(conn, store, gem, episode_code=CODE, panels=None, spend_limit=250, max_attempts=2, **kw)
        assert [(o.panel_id, o.attempt, bool(o.asset_key), bool(o.error)) for o in out] == [
            ("P1", 1, True, False), ("P2", 1, True, False), ("P3", 1, False, True), ("P4", 1, True, False),
            ("P5", 1, True, False)]
        assert [c[1] for c in gem.calls] == [2, 1, 1, 1, 2] and {c[2] for c in gem.calls} == {"9:16"}
        assert "Kristen does not appear" in gem.calls[1][0] and "No text of any kind" in gem.calls[1][0]
        assert im.total_spend(conn) == pytest.approx(4 * 0.069 + 0.001)
        # a second run only retries the panel without an image
        out = im.generate(conn, store, Gem(), episode_code=CODE, panels=None, spend_limit=250, max_attempts=2, **kw)
        assert [(o.panel_id, o.attempt) for o in out if o.asset_key] == [("P3", 2)]
        assert all("waiting for your review" in o.skipped for o in out if o.panel_id != "P3")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):   # workers can't decide
            conn.execute("UPDATE panel_images SET status = 'approved'")
        status = conn.execute("""SELECT c.status FROM current_asset_clearances c JOIN assets a ON a.id = c.asset_id
                                 WHERE a.asset_key = %s""", (f"{CODE}-R2-P1-A1",)).fetchone()[0]
        assert status == "pending"

    with editor() as conn:
        im.decide(conn, CODE, "P1", 1, "approved", None)
        with pytest.raises(im.ImageError, match="needs --note"):
            im.decide(conn, CODE, "P2", 1, "rejected", None)
        im.decide(conn, CODE, "P2", 1, "rejected", "Peter should be mid-dodge, not standing")
        with pytest.raises(im.ImageError, match="produced no image"):
            im.decide(conn, CODE, "P3", 1, "approved", None)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):   # only the decision columns are writable
            conn.execute("UPDATE panel_images SET prompt = 'x'")
        rows = dict(conn.execute("""SELECT a.asset_key, c.status FROM current_asset_clearances c
                                    JOIN assets a ON a.id = c.asset_id WHERE a.kind = 'illustration'""").fetchall())
        assert rows[f"{CODE}-R2-P1-A1"] == "cleared" and rows[f"{CODE}-R2-P2-A1"] == "rejected"
        index = im.write_sheet(conn, store, CODE, tmp_path / "sheet")
        page = index.read_text()
        assert "P1-a1.png" in page and "mid-dodge" in page and (tmp_path / "sheet" / "P1-a1.png").exists()

    with render() as conn:
        gem = Gem()
        out = im.generate(conn, store, gem, episode_code=CODE, panels=None, spend_limit=250, max_attempts=2, **kw)
        assert [(o.panel_id, o.attempt) for o in out if o.asset_key] == [("P2", 2)]
        assert "mid-dodge" in gem.calls[0][0]                        # the redraw is told what to fix
        out = im.generate(conn, store, Gem(), episode_code=CODE, panels=["P2"], spend_limit=250, max_attempts=2, **kw)
        assert "reached 2 drawings" in out[0].skipped
        out = im.generate(conn, store, Gem(), episode_code=CODE, panels=["P4"], spend_limit=0.3, max_attempts=3, **kw)
        assert "spend guard" in out[0].skipped

    # Agent 3 renders the live animatic: every panel approved and Kristen's voice chosen first.
    from app.adapters.vertex import GeminiResult, SpeechPrices, SpeechResult, pcm_to_wav
    from app.control import voice as v
    from app.control.queue import retry

    class Voice:
        def __init__(self):
            self.lines, self.cue_prompts = [], []

        def speak(self, model, text, voice, style, *, prices):
            self.lines.append((voice, text))
            seconds = max(len(text.split()) / 2.6, 0.5)
            return SpeechResult(pcm_to_wav(b"\x00\x00" * int(24000 * seconds)), seconds, 30, int(seconds * 25),
                                0.0005, model, True)

        def json_from_image(self, model, image, mime, prompt):
            self.cue_prompts.append(prompt)
            return GeminiResult({"cues": [{"cue": "circle", "target": "fist", "box_2d": [400, 300, 600, 600],
                                           "anchor_word": None, "label": "Rivalry"}]}, 1200, 40, 0.0004, model)

    from app.workers.render import AnimaticHandler

    gem_v = Voice()
    with worker() as conn:
        job = conn.execute("""SELECT j.id FROM jobs j JOIN episodes e ON e.id = j.episode_id
                              WHERE e.episode_code = %s AND j.stage = 'animatic' AND j.status = 'blocked'""",
                           (CODE,)).fetchone()[0]
    with operator() as conn:
        retry(conn, job, "operator_t")
    run_until_idle(worker, settings, store, {"animatic": AnimaticHandler(gemini=gem_v)})
    with worker() as conn:
        detail = conn.execute("SELECT blocked_detail FROM jobs WHERE id = %s", (job,)).fetchone()[0]
        assert "no approved image for P2, P3, P4, P5" in detail and not gem_v.lines   # nothing paid for
    with editor() as conn:
        for pid in ("P2", "P3", "P4", "P5"):
            im.decide(conn, CODE, pid, None, "approved", None)
    with operator() as conn:
        retry(conn, job, "operator_t")
    run_until_idle(worker, settings, store, {"animatic": AnimaticHandler(gemini=gem_v)})
    with worker() as conn:
        assert "voice isn't chosen" in conn.execute("SELECT blocked_detail FROM jobs WHERE id = %s",
                                                    (job,)).fetchone()[0]
    with render() as conn:
        v.samples(conn, store, gem_v, env="test", voices=["Sulafat"], text="Hi.", style=v.KRISTEN_STYLE,
                  model="gemini-3.8-flash-tts", prices=SpeechPrices(1.0, 20.0), spend_limit=20, actor="render_t")
    with editor() as conn:
        v.decide(conn, "Sulafat", "approved", None)
    with operator() as conn:
        retry(conn, job, "operator_t")
    run_until_idle(worker, settings, store, {"animatic": AnimaticHandler(gemini=gem_v)})
    with worker() as conn:
        status, detail = conn.execute("SELECT status, coalesce(blocked_detail, failure_reason) FROM jobs "
                                      "WHERE id = %s", (job,)).fetchone()
        assert status == "succeeded", detail
        beats = conn.execute("""SELECT jsonb_array_length(r.content->'beats') FROM episodes e
                                JOIN document_revisions r ON r.id = e.current_storyboard_revision_id
                                WHERE e.episode_code = %s""", (CODE,)).fetchone()[0]
        narr = conn.execute("SELECT voice_name, outcome FROM tts_requests WHERE purpose = 'narration'").fetchall()
        assert len(narr) == beats and {n for n in narr} == {("Sulafat", "generated")}
        render_row = conn.execute("""SELECT r.kind, (r.checks->>'duration_seconds')::float, r.checks->'errors'
                                     FROM renders r JOIN episodes e ON e.id = r.episode_id
                                     WHERE e.episode_code = %s ORDER BY r.id DESC LIMIT 1""", (CODE,)).fetchone()
        assert render_row[0] == "animatic" and render_row[1] > 5 and render_row[2] == []
        cost = conn.execute("""SELECT est_cost_usd, provider_calls FROM job_attempts WHERE job_id = %s
                               ORDER BY id DESC LIMIT 1""", (job,)).fetchone()
        assert float(cost[0]) > 0 and cost[1] >= beats
        assert conn.execute("""SELECT count(*) FROM assets a JOIN current_asset_clearances c ON c.asset_id = a.id
                               WHERE a.kind = 'narration' AND c.status = 'pending'""").fetchone()[0] == beats
    assert [line[0] for line in gem_v.lines[1:]] == ["Sulafat"] * beats   # first line was the sample

    # Editorial's technical pass queues the final cut, which waits until the live final render is built.
    from app.workers.editorial import EditorialHandler
    from app.workers.render import FinalRenderHandler

    run_until_idle(worker, settings, store, {"editorial_animatic": EditorialHandler("animatic"),
                                             "render": FinalRenderHandler()})
    with worker() as conn:
        left = conn.execute("""SELECT j.stage, j.status FROM jobs j JOIN episodes e ON e.id = j.episode_id
                               WHERE e.episode_code = %s AND j.status NOT IN ('succeeded', 'blocked', 'exhausted', 'cancelled')""",
                            (CODE,)).fetchall()
        assert left == []
        assert conn.execute("""SELECT j.status FROM jobs j JOIN episodes e ON e.id = j.episode_id
                               WHERE e.episode_code = %s AND j.stage = 'render'""", (CODE,)).fetchone() == ("blocked",)

    # The editor changes wording exactly: no model call, approved panels carry over, unchanged narration
    # lines are reused, and only the new line is read again.
    from app.control.images import approved_images
    from app.control.storyboards import StoryboardError, request_edits

    with editor() as conn:
        with pytest.raises(StoryboardError, match="not found"):
            request_edits(conn, CODE, [("words that are not there", "x")], "editor_t")
        revision, job3, cancelled, counts = request_edits(conn, CODE, [("He dodges.", "He ducks the punch.")],
                                                          "editor_t")
        assert revision == 2 and counts[0] >= 1
    calls_before = len(FakeScriptClaude.prompts)
    run_until_idle(worker, settings, store, {"script": ScriptHandler()})
    assert len(FakeScriptClaude.prompts) == calls_before          # applied word for word, no model call
    with worker() as conn:
        rev_id, rev, content = conn.execute("""SELECT r.id, r.revision, r.content FROM episodes e
                                               JOIN document_revisions r ON r.id = e.current_storyboard_revision_id
                                               WHERE e.episode_code = %s""", (CODE,)).fetchone()
        assert rev == 3 and "He ducks the punch." in [b["voiceover"] for b in content["beats"]]
        from app.contracts.handoffs import Storyboard
        carried = approved_images(conn, rev_id, Storyboard.model_validate(content))
        assert sorted(carried) == ["P1", "P2", "P3", "P4", "P5"] and all(a["carried"] for a in carried.values())
        narr_before = conn.execute("SELECT count(*) FROM tts_requests WHERE purpose = 'narration'").fetchone()[0]
    run_until_idle(worker, settings, store, {"animatic": AnimaticHandler(gemini=gem_v)})
    with worker() as conn:
        assert conn.execute("""SELECT j.status FROM jobs j JOIN episodes e ON e.id = j.episode_id
                               WHERE e.episode_code = %s AND j.stage = 'animatic' AND j.input_revision_id = %s""",
                            (CODE, rev_id)).fetchone() == ("succeeded",)
        assert conn.execute("SELECT count(*) FROM tts_requests WHERE purpose = 'narration'").fetchone()[0] \
            == narr_before + 1
    run_until_idle(worker, settings, store, {"editorial_animatic": EditorialHandler("animatic"),
                                             "render": FinalRenderHandler()})   # leave nothing queued

    # The editor approves the animatic they watched: its narration is cleared, the final cut reuses that
    # narration and the saved cue positions, and Agent 4 (fake Gemini) watches the exact cut and passes it.
    from app.workers import packaging
    from app.workers.review import RUBRIC, RULES_CHECK

    class Reviewer:
        def __init__(self):
            self.prompts = []

        def json_from_media(self, model, data, mime, prompt):
            self.prompts.append((mime, len(data), prompt))
            checks = {**RUBRIC, **RULES_CHECK, **packaging.review_check()}   # incl. packaging_delivered
            return GeminiResult({"checks": {k: True for k in checks}, "defects": [],
                                 "work_summary": fake_summary(prompt, "Clear reveal.")}, 9000, 120, 0.003, model)

    with worker() as conn:
        final_job, final_status, detail = conn.execute(
            """SELECT j.id, j.status, j.blocked_detail FROM jobs j JOIN episodes e ON e.id = j.episode_id
               WHERE e.episode_code = %s AND j.stage = 'render' AND j.input_revision_id = %s""",
            (CODE, rev_id)).fetchone()
        assert final_status == "blocked" and "approve it first" in detail
        anim_id, anim_sha = conn.execute("""SELECT id, sha256 FROM renders WHERE kind = 'animatic'
                                            AND storyboard_revision_id = %s ORDER BY id DESC LIMIT 1""",
                                         (rev_id,)).fetchone()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT approve_animatic(%s, %s)", (anim_id, anim_sha))
    with editor() as conn:
        with pytest.raises(psycopg.errors.IntegrityConstraintViolation, match="checksum"):
            conn.execute("SELECT approve_animatic(%s, %s)", (anim_id, "0" * 64))
    with editor() as conn:
        assert conn.execute("SELECT approve_animatic(%s, %s)", (anim_id, anim_sha)).fetchone()[0] >= 1
    with operator() as conn:
        retry(conn, final_job, "operator_t")
    speak_before, cues_before = len(gem_v.lines), len(gem_v.cue_prompts)
    reviewer = Reviewer()
    run_until_idle(worker, settings, store, {"render": FinalRenderHandler(gemini=gem_v),
                                             "editorial_final": EditorialHandler("final", gemini=reviewer)})
    assert (len(gem_v.lines), len(gem_v.cue_prompts)) == (speak_before, cues_before)   # nothing paid for again
    with worker() as conn:
        final = conn.execute("""SELECT r.id, r.captions_asset_id, m.content, r.settings->'approved_animatic_render_id'
                                FROM renders r JOIN document_revisions m ON m.id = r.manifest_revision_id
                                WHERE r.kind = 'final' AND r.storyboard_revision_id = %s""", (rev_id,)).fetchone()
        assert final[1] is not None and final[3] == anim_id
        entries = final[2]["entries"]
        assert {e["kind"] for e in entries} == {"illustration", "narration"}
        assert all(e["clearance_ref"] for e in entries)
        review = conn.execute("SELECT decision, release_checks FROM reviews WHERE render_id = %s AND stage = 'final'",
                              (final[0],)).fetchone()
        assert review[0] == "pass" and all(review[1].values()) and "narration_matches_script" in review[1]
    assert reviewer.prompts[0][0] == "video/mp4" and "VERIFIED CLAIMS" in reviewer.prompts[0][2]
    # Agent 4 checked the cut against the script agent's rule report; every AI agent wrote its own summary,
    # and the lessons they proposed wait as drafts for the editor.
    assert "THE SCRIPT AGENT'S RULE REPORT" in reviewer.prompts[0][2] and "rules_followed" in reviewer.prompts[0][2]
    assert "packaging_delivered" in reviewer.prompts[0][2] and "Title options: " in reviewer.prompts[0][2]
    with worker() as conn:
        pairs = set(conn.execute("""SELECT s.stage, s.author FROM job_summaries s JOIN episodes e ON e.id = s.episode_id
                                    WHERE e.episode_code = %s""", (CODE,)).fetchall())
        drafts = [t for (t,) in conn.execute("""SELECT l.text FROM current_lessons l JOIN episodes e ON e.id = l.episode_id
                                                WHERE e.episode_code = %s AND l.status = 'draft'""", (CODE,)).fetchall()]
    assert {("research", "agent"), ("script", "agent"), ("editorial_final", "agent")} <= pairs, pairs
    assert "Open on the dodge; the hook reads faster." in drafts and "Clear reveal." in drafts

    # An animatic rendered before renders listed their inputs: approving it still clears the narration it used.
    with psycopg.connect(settings.database_url, autocommit=True) as conn:   # schema owner simulates the old render
        old_id = conn.execute(
            """INSERT INTO renders (episode_id, kind, storyboard_revision_id, renderer_image, ffmpeg_build, settings,
                                    media_asset_id, sha256, checks)
               SELECT episode_id, kind, storyboard_revision_id, renderer_image, ffmpeg_build,
                      settings - 'inputs', media_asset_id, %s, checks FROM renders WHERE id = %s RETURNING id""",
            ("b" * 64, anim_id)).fetchone()[0]
        narr_ids = [r[0] for r in conn.execute(
            """SELECT a.id FROM assets a JOIN tts_requests t ON t.asset_id = a.id
               WHERE t.purpose = 'narration' AND t.episode_id = (SELECT id FROM episodes WHERE episode_code = %s)""",
            (CODE,)).fetchall()]
        for aid in narr_ids:   # pretend nothing was cleared yet
            conn.execute("INSERT INTO asset_clearances (asset_id, intended_use, status, decided_by) "
                         "VALUES (%s, 'production', 'pending', 'ci')", (aid,))
    with editor() as conn:
        assert conn.execute("SELECT approve_animatic(%s, %s)", (old_id, "b" * 64)).fetchone()[0] == beats

    # The editor approves the exact cut for release; the publisher uploads it privately. The first attempt
    # loses its connection mid-upload; the retry asks the session what arrived and finishes, never re-uploading.
    import os

    from app.adapters import youtube as ytm
    from app.control.approvals import approve
    from app.workers.publish import PublishHandler

    class FlakyGoogle:
        def __init__(self):
            self.uploads, self.sessions, self.puts, self.received, self.size = 0, 0, 0, 0, 0

        def __call__(self, method, url, headers, body, timeout):
            if url == ytm.TOKEN_URL:
                return 200, {}, b'{"access_token": "a"}'
            if url == ytm.UPLOAD_URL:
                self.sessions += 1
                self.size = int(headers["x-upload-content-length"])
                self.meta = json.loads(body)
                return 200, {"location": "https://upload.example/s/1"}, b""
            if headers.get("content-range", "").startswith("bytes */"):
                return (200, {}, b'{"id": "VIDLIVE1"}') if self.received >= self.size else \
                    (308, {"range": f"bytes=0-{self.received - 1}"}, b"")
            self.puts += 1
            if self.puts == 1:   # half the bytes arrive, then the connection drops
                self.received = self.size // 2
                raise ProviderError("youtube", "transient", "network error: ConnectionResetError")
            self.received = self.size
            return 200, {}, b'{"id": "VIDLIVE1"}'

    os.environ["PUBLISHER_STATE_DIR"] = str(tmp_path / "publisher-state")
    google = FlakyGoogle()
    pub = PublishHandler(youtube=ytm.YouTube(ytm.Credentials("cid", "sec", "r"), send=google))
    publisher = as_login("publisher_t")
    with worker() as conn:
        final_id, final_sha = conn.execute("SELECT id, sha256 FROM renders WHERE kind = 'final' "
                                           "AND storyboard_revision_id = %s", (rev_id,)).fetchone()
    with editor() as conn:
        out = approve(conn, CODE, final_id, final_sha, "UC-COMICSPY", title="  Flash has bullied Peter  since 1962 ")
    run_until_idle(publisher, settings, store, {"publish": pub})
    with publisher() as conn:
        status, ref = conn.execute("SELECT status, upload_session_ref FROM releases WHERE id = %s",
                                   (out["release_id"],)).fetchone()
        assert status == "ambiguous" and ref == f"publisher-state:release-{out['release_id']}"   # no URL in the DB
    with psycopg.connect(settings.database_url, autocommit=True) as conn:   # skip the backoff wait
        conn.execute("UPDATE jobs SET retry_at = now() WHERE id = %s", (out["publish_job_id"],))
    run_until_idle(publisher, settings, store, {"publish": pub})
    assert google.sessions == 1 and google.puts == 2                 # resumed, not re-uploaded
    assert google.meta["status"]["privacyStatus"] == "private"
    assert google.meta["snippet"]["title"] == "Flash has bullied Peter since 1962"   # the editor's pick
    assert "original illustrated reconstructions" in google.meta["snippet"]["description"]
    with publisher() as conn:
        assert conn.execute("SELECT status, youtube_video_id FROM releases WHERE id = %s",
                            (out["release_id"],)).fetchone() == ("uploaded_private", "VIDLIVE1")
    assert not list((tmp_path / "publisher-state").glob("*.json"))   # session credential removed
    with psycopg.connect(settings.database_url, autocommit=True) as conn:   # leave nothing queued for other tests
        conn.execute("""UPDATE jobs SET status = 'cancelled' WHERE episode_id = (SELECT id FROM episodes
                        WHERE episode_code = %s) AND status IN ('queued', 'retry_wait')""", (CODE,))

    # 2.5D parallax test: one depth map per approved panel (made once, counted in image spend), then a preview
    # file with the same panels and narration; nothing is approved or released.
    from app.control.depth import make_depths, parallax_preview

    class DepthGem:
        def __init__(self):
            self.calls = 0

        def generate_image(self, model, prompt, refs, *, prices, aspect_ratio, image_size):
            self.calls += 1
            assert "depth map" in prompt and len(refs) == 1
            return ImageResult(solid_png(rgb=(120, 120, 120)), "image/png", 1500, 1120, 0.068, model, "")

    dg = DepthGem()
    with render() as conn:
        spent = im.total_spend(conn)
        out = make_depths(conn, store, dg, env="test", episode_code=CODE, model="m", prices=prices,
                          spend_limit=250, actor="render_t")
        assert [d.panel_id for d in out if d.asset_key and not d.reused] == ["P1", "P2", "P3", "P4", "P5"]
        assert im.total_spend(conn) == pytest.approx(spent + 5 * 0.068)
        dest, again, seconds = parallax_preview(conn, store, settings, dg, episode_code=CODE,
                                                out_dir=tmp_path / "previews", actor="render_t")
        assert all(d.reused for d in again) and dg.calls == 5 and dest.exists() and seconds > 5

    # Veo test (option B): clips for chosen panels, made once and counted against the video spend guard; the
    # preview animates those panels and uses parallax for the rest.
    import subprocess

    from app.adapters.vertex import ClipResult
    from app.control import clips as cl

    sample = tmp_path / "veo.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=720x1280:rate=24:duration=2",
                    "-pix_fmt", "yuv420p", str(sample)], check=True)
    made, refs_seen = [], []

    def animate(image, mime, prompt, secs, references=None):
        made.append(prompt)
        if references is not None:      # Kristen walks through: her approved poses come with the panel art
            refs_seen.append([m for _, m in references])
        if "stacked picture" in prompt:   # the reveal gets filtered, like a real safety block
            raise ProviderError("vertex", "request", "Veo returned no clip (filtered)", cost=secs * 0.1)
        return ClipResult(sample.read_bytes(), "video/mp4", secs, secs * 0.1, "veo-test")

    with render() as conn:
        out = cl.make_clips(conn, store, animate, env="test", episode_code=CODE, panels=["P2", "P4"], model="veo-test",
                            seconds=4, usd_per_second=0.1, spend_limit=20, actor="render_t")
        assert [(c.panel_id, bool(c.asset_key), bool(c.error)) for c in out] == [("P2", True, False),
                                                                               ("P4", False, True)]
        assert cl.total_spend(conn) == pytest.approx(0.8)
        settings2 = settings.model_copy(update={"video_model": "veo-test", "video_usd_per_second": 0.1})
        dest, again, total = cl.veo_preview(conn, store, settings2, animate, episode_code=CODE, panels=["P2"],
                                            seconds=4, out_dir=tmp_path / "previews", actor="render_t")
        assert again[0].reused and dest.exists() and len(made) == 2 and total > 5
        assert "spend guard" in cl.make_clips(conn, store, animate, env="test", episode_code=CODE, panels=["P1"],
                                              model="veo-test", seconds=8, usd_per_second=0.1, spend_limit=1.0,
                                              actor="render_t")[0].error
        # Reference-to-video: the same panel and prompt with Kristen's poses is a different clip, reused after.
        kw = {"env": "test", "episode_code": CODE, "panels": ["P2"], "model": "veo-test", "seconds": 8,
              "usd_per_second": 0.1, "spend_limit": 20, "actor": "render_t", "prompts": {"P2": made[0]},
              "references": {"P2": ["reference_portrait", "walking_toward_camera"]}}
        hosted = cl.make_clips(conn, store, animate, **kw)
        assert hosted[0].asset_key and not hosted[0].reused and refs_seen == [["image/png", "image/png"]]
        assert cl.make_clips(conn, store, animate, **kw)[0].reused and len(refs_seen) == 1
        refs = conn.execute("SELECT reference_assets FROM panel_clips ORDER BY id DESC LIMIT 1").fetchone()[0]
        assert refs == ["KRISTEN-REFERENCE-PORTRAIT", "KRISTEN-WALKING-TOWARD-CAMERA"]
