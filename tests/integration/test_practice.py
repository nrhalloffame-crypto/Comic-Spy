"""Animation course practice against PostgreSQL: Agent 2's plan with its card report, Agent 4's grade, the redo."""
import json
import re

import pytest

psycopg = pytest.importorskip("psycopg")

CODE = "CS-060"


class FakeClaude:
    def __init__(self, bad_first=False):
        self.calls, self.bad_first, self.users = 0, bad_first, []

    def structured(self, *, system, user, schema, max_tokens=8000):
        from app.adapters.models import StructuredResult, Usage

        self.calls += 1
        self.users.append(user)
        ids = re.findall(r"^\[(C-M3-\d\d)\] \(course card\)", system, re.MULTILINE)
        # Panels Kristen isn't drawn in (the brief says so): she walks through them and the clip stages the shot.
        away = set(re.findall(r"^- (P\d) [^\n]*\n(?:  [^\n]*\n)*?  Kristen not in the art", user + "\n", re.MULTILINE))
        def beats(p):
            bad = self.bad_first and self.calls == 1 and p == "P1"
            if p in away:
                return [{"on_words": "FIXTURE line", "camera": "hold", "target": "centre", "strength": "gentle",
                         "effect": "none", "sound_word": ""}]
            return [{"on_words": "not in the line" if bad else "FIXTURE line", "camera": "push_to",
                     "target": "the comic cover", "strength": "strong" if p == "P1" else "medium",
                     "effect": "impact_burst" if p == "P1" else "none", "sound_word": "WHAM!" if p == "P1" else ""}]
        def host(p):
            if p in away:
                return {"appears": True, "enter_from": "right", "stop_at": "left", "stop_pose": "inspecting_clue",
                        "keep_clear": "the evidence",
                        "action": "walks in along the bottom edge, points a paw at the evidence, stops and looks up"}
            return {"appears": False, "enter_from": "none", "stop_at": "none", "stop_pose": "none", "action": "",
                    "keep_clear": ""}
        panels = [{"panel_id": p, "transition_in": "slide_left", "beats": beats(p), "feel": "lively",
                   "characters": [{"who": "Kristen", "motion": "blinks, then glances toward the evidence"}],
                   "clip_seconds": 8, "host": host(p), "cards_applied": ["C-M3-01"]}
                  for p in ("P1", "P2", "P3", "P4", "P5")]
        rules = [{"id": i, "status": "not_relevant" if i in ("C-M3-11", "C-M3-12") else "applied",
                  "note": "no AI clips in practice" if i in ("C-M3-11", "C-M3-12") else "planned for it"} for i in ids]
        data = {"panels": panels, "work_summary": {"what_i_did": "Planned motion.", "key_decisions": ["P4 strongest"],
                                                   "problems_and_fixes": [], "rules": rules,
                                                   "lesson_proposed": None, "open_issues": []}}
        return StructuredResult(data, Usage(5000, 900, 0.02), "claude-sonnet-5-5", "tool_use")


class FakeGemini:
    def json_from_media(self, model, data, mime, prompt, max_tokens=8192):
        self.max_tokens = max_tokens
        from app.adapters.vertex import GeminiResult

        ids = re.findall(r"^\[((?:C-M3|COMIC)-\d+)\]", prompt, re.MULTILINE)
        cards = [{"id": i, "status": "fail" if i == "C-M3-07" else "pass", "note": "seen", "at": "0:14"} for i in ids]
        assert "constant-speed push-in to the centre" in prompt          # judged against the current cut
        return GeminiResult({"cards": cards, "summary": "Smooth.", "top_fixes": ["Pause P4 longer"],
                             "improvement": "better", "what_improved": ["camera goes to the fist"]},
                            9000, 200, 0.004, model)


@pytest.fixture
def env(migrated, first_import, logins, tmp_path):
    from app.config import load_settings
    from app.workers import fixtures

    settings = load_settings({"DATABASE_URL": migrated, "APP_ENV": "test", "STORAGE_BACKEND": "local",
                              "LOCAL_STORAGE_ROOT": str(tmp_path / "store"), "VAULT_PATH": str(tmp_path / "vault")})
    with psycopg.connect(migrated, autocommit=True) as conn:   # owner: give the episode a storyboard
        ep = conn.execute("SELECT id FROM episodes WHERE episode_code = %s", (CODE,)).fetchone()[0]
        doc = conn.execute("INSERT INTO documents (episode_id, kind) VALUES (%s, 'storyboard') RETURNING id",
                           (ep,)).fetchone()[0]
        sb = fixtures.storyboard(CODE, 60, "Marvel · Peter Parker", 1, "1.11").model_dump(mode="json")
        rev = conn.execute(
            """INSERT INTO document_revisions (document_id, revision, schema_version, handoff_status, content,
                                               content_sha256, created_by)
               VALUES (%s, 1, 'storyboard/1', 'ready_for_production', %s::jsonb, %s, 'ci') RETURNING id""",
            (doc, json.dumps(sb), "0" * 64)).fetchone()[0]
        conn.execute("UPDATE episodes SET current_storyboard_revision_id = %s WHERE id = %s", (rev, ep))
    return settings, lambda login: psycopg.connect(logins[login], autocommit=True), ep


def test_plan_report_grade_and_redo(env, tmp_path):
    from app.control.practice import PracticeError, grade_practice, make_plan, show

    settings, as_login, ep = env
    claude = FakeClaude(bad_first=True)
    with as_login("worker_t") as conn:
        plan = make_plan(conn, claude, episode_code=CODE, module="M3")
    assert claude.calls == 2 and "isn't in this panel's narration" in claude.users[1]   # repaired once
    assert plan["attempt"] == 1 and [p["panel_id"] for p in plan["panels"]] == ["P1", "P2", "P3", "P4", "P5"]
    assert [p["panel_id"] for p in plan["panels"] if p["host"]["appears"]] == ["P2", "P3", "P4"]
    assert "P2 screen_setup" in claude.users[0] and "Kristen not in the art" in claude.users[0]
    report = {r["id"]: r["status"] for r in plan["work_summary"]["rules"]}
    assert len(report) == 12 and report["C-M3-11"] == "not_relevant" and report["C-M3-07"] == "applied"

    with as_login("render_t") as conn, pytest.raises(PracticeError, match="practice render"):
        grade_practice(conn, FakeGemini(), settings, episode_code=CODE, module="M3", report_dir=tmp_path)

    video = tmp_path / "practice.mp4"
    video.write_bytes(b"fake video")
    with as_login("render_t") as conn:     # stand-in for the render step (the renderer is tested on its own)
        conn.execute("""INSERT INTO course_practice (episode_id, module, step, attempt, content)
                        VALUES (%s, 'M3', 'render', 1, %s::jsonb)""",
                     (ep, json.dumps({"plan_id": conn.execute(
                         "SELECT max(id) FROM course_practice WHERE step = 'plan'").fetchone()[0],
                         "file": str(video)})))
        g = grade_practice(conn, FakeGemini(), settings, episode_code=CODE, module="M3", report_dir=tmp_path)
    assert (g["passed"], g["graded"], g["result"], g["improvement"]) == (16, 17, "pass", "better")
    card = open(g["report"]).read()
    assert "| C-M3-07 A beat of stillness before the reveal | FAIL |" in card and "Agent 2's card report" in card
    assert "better than the current cut" in card and "camera goes to the fist" in card
    assert "| COMIC-1 Every scene moves with the narration | PASS |" in card and "WHAM!" in card
    assert "| COMIC-5 Kristen walks through the scene, narrating | PASS |" in card

    # The redo: Agent 2's next plan is briefed with Agent 4's failed cards.
    claude2 = FakeClaude()
    with as_login("worker_t") as conn:
        again = make_plan(conn, claude2, episode_code=CODE, module="M3")
        shown = show(conn, CODE, "M3")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE course_practice SET module = 'M1'")
    assert again["attempt"] == 2 and again["feedback_from"] is not None
    assert "[C-M3-07] fail: seen" in claude2.users[0] and "Pause P4 longer" in claude2.users[0]
    assert shown.plan["feedback_from"] == again["feedback_from"] and shown.grade["result"] == "pass"
