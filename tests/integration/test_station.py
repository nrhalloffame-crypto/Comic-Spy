"""Production Station (migration 0024) against a real database: the editor's login drives every change.

Uses CS-040 (a topic no other test touches) and cancels anything it queues, so later tests that run the whole
queue (test_trace) see no extra jobs.
"""
import json

import pytest

psycopg = pytest.importorskip("psycopg")

CODE = "CS-040"


@pytest.fixture
def env(migrated, first_import, logins, tmp_path):
    from urllib.parse import urlsplit, urlunsplit

    from app.adapters.storage import LocalStore
    from app.config import load_settings
    from app.control.access import add_login

    # The station connects with one login that is both operator and editor (OPERATOR_LOGIN in .env).
    with psycopg.connect(migrated, autocommit=True) as conn:
        pw = add_login(conn, "station_t", ["operator", "editor"], "station_t-pw")
    parts = urlsplit(migrated)
    station_url = urlunsplit(parts._replace(
        netloc=f"station_t:{pw}@{parts.hostname}" + (f":{parts.port}" if parts.port else "")))
    settings = load_settings({"DATABASE_URL": station_url, "APP_ENV": "test", "STORAGE_BACKEND": "local",
                              "LOCAL_STORAGE_ROOT": str(tmp_path / "store"), "VAULT_PATH": str(tmp_path / "vault"),
                              "YOUTUBE_CHANNEL_ID": "UC-station-test"})
    store = LocalStore(settings.local_storage_root, settings.max_upload_bytes)
    yield settings, store, station_url
    with psycopg.connect(migrated, autocommit=True) as conn:   # leave nothing queued for later tests
        conn.execute("""UPDATE jobs SET status = 'cancelled', finished_at = now() WHERE episode_id =
                        (SELECT id FROM episodes WHERE episode_code = %s) AND status IN ('queued', 'retry_wait')""",
                     (CODE,))


class FakeClaude:
    def __init__(self):
        self.calls = []

    def chat(self, *, system, messages, max_tokens=2000):
        from app.adapters.models import ChatResult, Usage

        self.calls.append((system, messages))
        return ChatResult("Agent 1 is queued; nothing needs you yet.", Usage(1200, 40, 0.0028), "claude-test")


def test_station_end_to_end(env, logins, migrated):
    from app.knowledge.brief import build_briefing
    from app.station import actions, queries
    from app.station.actions import ActionError

    settings, store, url = env

    with psycopg.connect(url) as conn:
        topics = queries.next_topics(conn, "Bruce")
        assert any(t["code"] == CODE for t in topics)
        assert queries.next_topics(conn, "zzz-no-such-topic") == []
        r = actions.start_research(conn, CODE)          # New project
        conn.commit()
        assert r["job_id"] and "started" in r["message"]
        with pytest.raises(ActionError, match="already has jobs|not eligible"):
            actions.start_research(conn, CODE)
        conn.rollback()

        assert CODE in [e["code"] for e in queries.episodes(conn)]
        v = queries.agent_view(conn, settings, CODE, 1)
        assert v["steps"][0]["state"] == "queued" and v["status"] == "queued"
        assert v["episode"]["live"] is True
        for n in range(1, 7):                            # every tab renders on a fresh Short
            queries.agent_view(conn, settings, CODE, n)
        assert [a["num"] for a in queries.agents_summary(conn, CODE)] == [1, 2, 3, 4, 5, 6]

        # Notes: saved by the editor, empty ones refused.
        with pytest.raises(ActionError):
            actions.add_note(conn, CODE, 1, "   ")
        actions.add_note(conn, CODE, 1, "Use the rooftop scene, not the alley")
        actions.add_note(conn, CODE, 2, "Keep the hook under six words")
        conn.commit()
        with pytest.raises(ActionError, match="no storyboard"):
            actions.revise_storyboard(conn, CODE)
        conn.rollback()
        with pytest.raises(ActionError, match="no storyboard"):
            actions.draw_panels(conn, settings, CODE)
        conn.rollback()
        episode_id = queries.episode(conn, CODE)["id"]

    # The agent's next run gets its notes first in the briefing and marks them used (worker login).
    with psycopg.connect(logins["worker_t"]) as conn:
        b = build_briefing(conn, settings, "research", episode_id, attempt_id=lambda: 987654)
        conn.commit()
    assert b.notes == ["Use the rooftop scene, not the alley"]
    assert "THE EDITOR'S NOTES" in b.text() and "rooftop scene" in b.text()
    with psycopg.connect(logins["worker_t"]) as conn:
        assert build_briefing(conn, settings, "research", episode_id).notes == []     # used once
        assert build_briefing(conn, settings, "script", episode_id).notes == ["Keep the hook under six words"]
    with psycopg.connect(url) as conn:
        used = queries.notes(conn, episode_id, 1)[0]
        assert used["used_by"] == "job attempt 987654" and used["used_at"]
        with pytest.raises((psycopg.errors.InsufficientPrivilege, psycopg.errors.CheckViolation)):  # kept as written
            conn.execute("UPDATE station_notes SET note = 'changed' WHERE id = %s", (used["id"],))
        conn.rollback()
    with psycopg.connect(migrated) as conn:                       # even the owner can't rewrite or re-use one
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("UPDATE station_notes SET used_by = 'again', used_at = now() WHERE id = %s", (used["id"],))
        conn.rollback()
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("DELETE FROM station_notes WHERE id = %s", (used["id"],))

    # Drawing requests: one open per Short; the render worker settles them (here: no storyboard -> failed).
    with psycopg.connect(url) as conn:
        conn.execute("INSERT INTO station_tasks (kind, episode_id, args) VALUES ('panel_images', %s, '{}')", (episode_id,))
        with pytest.raises(psycopg.errors.UniqueViolation):
            conn.execute("INSERT INTO station_tasks (kind, episode_id, args) VALUES ('panel_images', %s, '{}')",
                         (episode_id,))
        conn.rollback()
        conn.execute("INSERT INTO station_tasks (kind, episode_id, args) VALUES ('panel_images', %s, %s::jsonb)",
                     (episode_id, json.dumps({"panels": ["P1"]})))
        conn.commit()
    from app.station.tasks import run_next

    def render_conn():
        return psycopg.connect(logins["render_t"], autocommit=True)

    assert run_next(render_conn, settings, store, gemini_factory=lambda s: object()) is True
    assert run_next(render_conn, settings, store, gemini_factory=lambda s: object()) is False
    with psycopg.connect(url) as conn:
        t = queries.tasks(conn, episode_id)[0]
        assert t["status"] == "failed" and "storyboard" in t["error"]

    # Claude chat (fake client): the question and the answer are both kept, with the answer's cost.
    fake = FakeClaude()
    with psycopg.connect(url) as conn:
        r = actions.chat(conn, settings, None, CODE, "What's next for CS-040?", client=fake)
        conn.commit()
        assert r["reply"].startswith("Agent 1") and r["cost"] == pytest.approx(0.0028)
        system, messages = fake.calls[0]
        assert "<station_data>" in system and CODE in system and "Agent 6" in system
        assert messages == [{"role": "user", "content": "What's next for CS-040?"}]
        actions.chat(conn, settings, r["chat_id"], CODE, "And after that?", client=fake)
        conn.commit()
        assert [m["role"] for m in queries.chat_messages(conn, r["chat_id"])] == ["user", "assistant", "user", "assistant"]
        assert len(fake.calls[1][1]) == 3
        assert queries.chats(conn)[0]["id"] == r["chat_id"]
        assert queries.chat_estimate(conn) == pytest.approx(0.0028)

        # Spend, approvals and history read across everything.
        meters = {m["key"]: m for m in queries.spend(conn, settings)}
        assert meters["chat"]["spent"] == pytest.approx(0.0056) and meters["images"]["limit"] == settings.image_spend_limit_usd
        waiting = queries.approvals(conn)
        assert set(waiting) == {"finals", "animatics", "images", "claims", "cast3d", "count"}
        assert isinstance(waiting["cast3d"], list)  # 3D cast models (Phase 2b)
        types = {h["type"] for h in queries.history(conn)}
        assert {"note", "chat", "task", "action"} <= types
        assert all(h["code"] == CODE for h in queries.history(conn, "note"))
        assert queries.history(conn, "", "rooftop")[0]["type"] == "note"

        # Approval errors come back as plain messages.
        with pytest.raises(ActionError, match="does not belong"):
            actions.approve_final(conn, settings, CODE, 999999, "0" * 64, None)
        conn.rollback()
        with pytest.raises(ActionError, match="no animatic"):
            actions.approve_animatic(conn, CODE, None)
        conn.rollback()
        with pytest.raises(ActionError, match="no job"):
            actions.retry_job(conn, 999999)
        conn.rollback()

        # Every Short other tests have started renders on every tab (richer states: briefs, storyboards).
        for e in queries.episodes(conn):
            for n in range(1, 7):
                queries.agent_view(conn, settings, e["code"], n)
        assert queries.chat_context(conn, settings, None)


def test_station_http(env):
    from app.db import connect
    from app.station.server import Station

    settings, store, _ = env
    st = Station(settings, connect, store)
    local = {"Host": "localhost:8800"}
    r = st.handle("GET", "/api/overview", local, b"")
    assert r.status == 200, r.body
    o = json.loads(r.body)
    assert o["login"] == "station_t" and set(o["roles"]) >= {"operator", "editor"}
    assert o["episode"] and len(o["agents"]) == 6 and o["spend"]
    r = st.handle("GET", f"/api/agent/1?episode={o['episode']}", local, b"")
    assert r.status == 200 and json.loads(r.body)["num"] == 1
    assert st.handle("GET", "/api/agent/1?episode=CS-999", local, b"").status == 404
    assert st.handle("GET", "/api/history?type=note", local, b"").status == 200
    assert st.handle("GET", "/api/history?type=bogus", local, b"").status == 400
    assert st.handle("GET", "/api/approvals", {"Host": "evil.example:8800"}, b"").status == 403

    post = {**local, "Content-Type": "application/json", "X-Comic-Spy-Station": "1"}
    body = json.dumps({"episode": CODE, "text": "Check the 1989 annual too"}).encode()
    assert st.handle("POST", "/api/agent/1/notes", {**local, "Content-Type": "application/json"}, body).status == 403
    assert st.handle("POST", "/api/agent/1/notes", {**post, "Origin": "https://evil.example"}, body).status == 403
    r = st.handle("POST", "/api/agent/1/notes", post, body)
    assert r.status == 200 and "Agent 1 follows it" in json.loads(r.body)["message"]
    r = st.handle("POST", "/api/actions", post, json.dumps({"episode": CODE, "action": "nope"}).encode())
    assert r.status == 400
    r = st.handle("POST", "/api/actions", post, json.dumps({"episode": CODE, "action": "draw_panels"}).encode())
    assert r.status == 400 and "storyboard" in json.loads(r.body)["error"]
