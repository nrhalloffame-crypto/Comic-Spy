"""Production Station pieces that need no database: routing and its guards, agent catalogue, notes in prompts."""
import json
import re
from pathlib import Path

import pytest

from app.config import load_settings
from app.station import catalog
from app.station.actions import ActionError
from app.station.server import STATIC, Station

LOCAL = {"Host": "localhost:8800"}
POST = {**LOCAL, "Content-Type": "application/json", "X-Comic-Spy-Station": "1"}


def _station(**env):
    settings = load_settings({"DATABASE_URL": "postgresql://unused/unused", "APP_ENV": "test",
                              "STORAGE_BACKEND": "local", **env})

    def no_db(_url):
        raise AssertionError("this request should not reach the database")

    return Station(settings, no_db, store=None)


def test_every_job_stage_belongs_to_one_agent():
    from app.contracts.jobs import Stage

    assert set(catalog.AGENT_OF_STAGE) == {s.value for s in Stage}
    assert [a.num for a in catalog.AGENTS] == [1, 2, 3, 4, 5, 6]
    assert set(catalog.STAGE_LABELS) == {s.value for s in Stage}


def test_agent_badge():
    assert catalog.agent_status(["done", "blocked", "active"]) == "blocked"
    assert catalog.agent_status(["done", "active"]) == "active"
    assert catalog.agent_status(["done", "done"]) == "done"
    assert catalog.agent_status(["done", "todo"]) == "partial"
    assert catalog.agent_status(["todo"]) == "todo"
    assert catalog.step_state("exhausted") == "blocked" and catalog.step_state(None) == "todo"


def test_only_localhost_is_answered():
    st = _station()
    assert st.handle("GET", "/", {"Host": "attacker.example"}, b"").status == 403
    assert st.handle("GET", "/", {"Host": "localhost.attacker.example:8800"}, b"").status == 403
    for host in ("localhost:8800", "127.0.0.1:8800", "[::1]:8800", "localhost"):
        assert st.handle("GET", "/", {"Host": host}, b"").status == 200, host


def test_page_and_static_files():
    st = _station()
    r = st.handle("GET", "/", LOCAL, b"")
    assert r.status == 200 and b"Production Station" in r.body and r.headers["Content-Type"].startswith("text/html")
    assert st.handle("GET", "/static/app.js", LOCAL, b"").status == 200
    assert st.handle("GET", "/static/../server.py", LOCAL, b"").status == 404
    assert st.handle("GET", "/static/%2e%2e/server.py", LOCAL, b"").status == 404
    assert st.handle("GET", "/static/nope.css", LOCAL, b"").status == 404
    assert st.handle("GET", "/api/nothing", LOCAL, b"").status == 404
    assert st.handle("DELETE", "/", LOCAL, b"").status == 405


def test_security_headers_allow_only_this_page_and_media():
    st = _station(S3_PUBLIC_ENDPOINT_URL="http://localhost:9000")
    csp = st.security_headers()["Content-Security-Policy"]
    assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert "media-src 'self';" in csp and "localhost:9000" not in csp   # the station serves media itself
    assert st.security_headers()["X-Frame-Options"] == "DENY"


def test_changes_need_the_station_header_json_and_a_local_origin():
    st = _station()
    body = json.dumps({"episode": "CS-001", "text": "hi"}).encode()
    assert st.handle("POST", "/api/agent/1/notes", {**LOCAL, "Content-Type": "application/json"}, body).status == 403
    assert st.handle("POST", "/api/agent/1/notes", {**POST, "Origin": "https://evil.example"}, body).status == 403
    assert st.handle("POST", "/api/agent/1/notes", {**POST, "Content-Type": "text/plain"}, body).status == 415
    assert st.handle("POST", "/api/agent/1/notes", POST, b"{not json").status == 400
    assert st.handle("POST", "/api/agent/1/notes", POST, b"[1, 2]").status == 400
    assert st.handle("POST", "/api/agent/1/notes", POST, b"{}" + b" " * 70000).status == 413
    r = st.handle("POST", "/api/agent/1/notes", POST, json.dumps({"episode": "../etc", "text": "x"}).encode())
    assert r.status == 400 and "choose a Short" in json.loads(r.body)["error"]


def test_errors_become_messages(monkeypatch):
    from contextlib import contextmanager

    from app.station import actions

    @contextmanager
    def fake_connect(_url):
        yield object()

    st = _station()
    st.connect = fake_connect

    def refuse(conn, code, agent, text):
        raise ActionError("write the instruction first")

    monkeypatch.setattr(actions, "add_note", refuse)
    r = st.handle("POST", "/api/agent/2/notes", {**POST, "Origin": "http://localhost:8800"},
                  json.dumps({"episode": "cs-002", "text": ""}).encode())
    assert r.status == 400 and json.loads(r.body) == {"error": "write the instruction first"}

    class Denied(Exception):
        sqlstate = "42501"

    def denied(conn, code, agent, text):
        raise Denied("permission denied for table station_notes")

    monkeypatch.setattr(actions, "add_note", denied)
    r = st.handle("POST", "/api/agent/2/notes", POST, json.dumps({"episode": "CS-002", "text": "x"}).encode())
    assert r.status == 403 and "operator and editor roles" in json.loads(r.body)["error"]

    def boom(conn, code, agent, text):
        raise RuntimeError("database went away")

    monkeypatch.setattr(actions, "add_note", boom)
    r = st.handle("POST", "/api/agent/2/notes", POST, json.dumps({"episode": "CS-002", "text": "x"}).encode())
    assert r.status == 500 and "database went away" in json.loads(r.body)["error"]


def test_page_never_inserts_server_text_as_html():
    js = (STATIC / "app.js").read_text()
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write", js)
    html = (STATIC / "index.html").read_text()
    assert "<script>" not in html and "style=" not in html   # the CSP allows neither inline scripts nor styles


def test_notes_lead_the_briefing():
    from app.knowledge.brief import Briefing

    plain = Briefing("research").text()
    assert "EDITOR'S NOTES" not in plain
    b = Briefing("research", notes=["Use the rooftop scene", "Check the 1989 annual"])
    text = b.text()
    assert text.index("EDITOR'S NOTES") < text.index("No briefing rules")
    assert "- Use the rooftop scene\n- Check the 1989 annual" in text


def test_editor_notes_reach_panel_drawings():
    from app.control.images import panel_prompt
    from app.workers.fixtures import storyboard

    sb = storyboard("CS-001", 1, "Spider-Man", 1, "v1.11")
    assert "editor's notes" not in panel_prompt(sb, sb.panels[1], [], [])
    p = panel_prompt(sb, sb.panels[1], [], ["rejected once"], editor_notes=["warmer evening light"])
    assert "(warmer evening light)" in p and "(rejected once)" in p


def test_claude_chat_call():
    from app.adapters.http import ProviderError
    from app.adapters.models import ClaudeClient

    sent = []

    def transport(provider, url, payload, headers, timeout):
        sent.append(payload)
        return {"content": [{"type": "text", "text": "Approve the animatic first."}], "stop_reason": "end_turn",
                "usage": {"input_tokens": 1000, "output_tokens": 100}, "model": "claude-x"}

    c = ClaudeClient("k", "claude-x", timeout=5, usd_per_mtok_in=2, usd_per_mtok_out=10, transport=transport)
    r = c.chat(system="sys", messages=[{"role": "user", "content": "next?", "extra": "dropped"}])
    assert r.text == "Approve the animatic first." and r.usage.cost_usd == pytest.approx(0.003)
    assert sent[0]["messages"] == [{"role": "user", "content": "next?"}]
    assert "tools" not in sent[0] and "output_config" not in sent[0]   # read and advise only

    def empty(*a):
        return {"content": [], "stop_reason": "refusal", "usage": {}}

    with pytest.raises(ProviderError):
        ClaudeClient("k", "m", timeout=5, usd_per_mtok_in=1, usd_per_mtok_out=1, transport=empty).chat(
            system="s", messages=[{"role": "user", "content": "x"}])


def test_static_files_ship_in_the_package():
    import tomllib

    cfg = tomllib.loads((Path(__file__).resolve().parents[2] / "pyproject.toml").read_text())
    assert "static/*" in cfg["tool"]["setuptools"]["package-data"]["app.station"]


def test_practice_videos_only_from_their_own_folder(tmp_path, monkeypatch):
    from app.control import promote

    monkeypatch.setattr(promote, "REPO_ROOT", tmp_path)
    folder = tmp_path / "build" / "renders" / "CS-001"
    folder.mkdir(parents=True)
    good = folder / "practice-M3-a4-20261122-144207.mp4"
    good.write_bytes(b"0123456789")
    (tmp_path / "secret.mp4").write_bytes(b"x")
    assert promote.practice_file("CS-001", "practice-M3-a4-20261122-144207.mp4") == good
    assert promote.practice_file("CS-001", "../../practice-M3-a4-20261122-144207.mp4") == good   # name only
    for bad in ("secret.mp4", "../../../secret.mp4", "practice-M3-a4-20261122-144208.mp4", ".env"):
        with pytest.raises(promote.PromoteError):
            promote.practice_file("CS-001", bad)

    st = _station()
    url = "/practice/CS-001/practice-M3-a4-20261122-144207.mp4"
    r = st.handle("GET", url, LOCAL, b"")
    assert r.status == 200 and r.body == b"0123456789" and r.headers["Accept-Ranges"] == "bytes"
    r = st.handle("GET", url, {**LOCAL, "Range": "bytes=2-5"}, b"")
    assert r.status == 206 and r.body == b"2345" and r.headers["Content-Range"] == "bytes 2-5/10"
    r = st.handle("GET", url, {**LOCAL, "Range": "bytes=7-"}, b"")
    assert r.status == 206 and r.body == b"789"
    r = st.handle("GET", url, {**LOCAL, "Range": "bytes=-3"}, b"")
    assert r.status == 206 and r.body == b"789"
    assert st.handle("GET", url, {**LOCAL, "Range": "bytes=50-"}, b"").status == 416
    assert st.handle("GET", "/practice/CS-001/secret.mp4", LOCAL, b"").status == 404
    assert st.handle("GET", "/practice/CS-001/..%2Fsecret.mp4", LOCAL, b"").status == 404


def test_cast_references_attach_by_name():
    from app.control.cast import in_panel, load_cast

    cast = load_cast()
    assert [m.slug for m in cast] == ["peter_parker", "flash_thompson"]
    assert all(m.file.is_file() and m.look for m in cast)
    names = lambda *t: [m.slug for m in in_panel(list(t), cast)]   # noqa: E731
    assert names("Flash swings at Peter in the hallway") == ["peter_parker", "flash_thompson"]
    assert names("A teen bitten by a spider; a flash of green light") == []
    assert names("Flash Thompson's credits card") == ["flash_thompson"]
    assert names("Kristen on a rooftop", "Peter Parker dodges") == ["peter_parker"]


def test_cast_references_reach_the_prompt():
    from app.control.cast import load_cast
    from app.control.images import panel_prompt
    from app.workers.fixtures import storyboard

    sb = storyboard("CS-001", 1, "Spider-Man", 1, "v1.11")
    flash = [m for m in load_cast() if m.slug == "flash_thompson"]
    p = panel_prompt(sb, sb.panels[1], [], [], cast=flash, first_cast_image=2)
    assert "Attached image 2 is the channel's official reference for Flash Thompson" in p
    assert "letterman jacket" in p
