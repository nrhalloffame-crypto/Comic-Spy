"""Animation course Phase 2 against PostgreSQL: catalogue, viewings with cost and cap, notes in briefings."""
import pytest

psycopg = pytest.importorskip("psycopg")


class FakeGemini:
    def __init__(self, bad=(), unseen=()):
        self.bad, self.unseen, self.urls = set(bad), set(unseen), []

    def json_from_video(self, model, url, prompt, max_tokens=8192):
        from app.adapters.vertex import GeminiResult

        self.urls.append(url)
        vid = url.rsplit("=", 1)[1]
        if vid in self.bad:
            return GeminiResult({"summary": "too short"}, 30000, 10, 0.01, model)
        data = {"lesson_title": "t", "duration_seconds": 120,
                "summary": "Ease into and out of camera moves so the viewer's eye can follow the subject.",
                "key_ideas": [{"at": "0:30", "idea": "Ease in and ease out", "explanation": "Slow at both ends."}],
                "for_comic_spy": {"agent2_storyboard": [], "agent3_render": ["Ease every push-in"],
                                  "agent4_review": ["Flag push-ins that jolt"]},
                "also_fits_modules": ["M4"], "visual_examples": []}
        if vid == "3Iu1Z0h1i1Y":   # a lesson with nothing for the agents
            data["for_comic_spy"] = {"agent2_storyboard": [], "agent3_render": [], "agent4_review": []}
        # Gemini got the prompt but not the video (#190): plausible notes from memory, ~1,000 input tokens.
        return GeminiResult(data, 1100 if vid in self.unseen else 30000, 900, 0.02, model)


@pytest.fixture
def env(migrated, first_import, logins, tmp_path):
    from app.config import load_settings

    settings = load_settings({"DATABASE_URL": migrated, "APP_ENV": "test", "STORAGE_BACKEND": "local",
                              "LOCAL_STORAGE_ROOT": str(tmp_path / "store"), "VAULT_PATH": str(tmp_path / "vault")})
    return settings, lambda login: psycopg.connect(logins[login], autocommit=True)


def test_viewings_are_recorded_capped_and_resumable(env, tmp_path):
    from app.control.course import (
        CourseError,
        export,
        load_catalogue,
        status,
        study,
        total_spend,
    )
    from app.knowledge.embed import HashEmbedder
    from app.knowledge.store import search, sync

    settings, as_login = env
    with as_login("render_t") as conn:
        assert load_catalogue(conn, settings.course_catalogue) == 189
        assert load_catalogue(conn, settings.course_catalogue) == 0          # idempotent
        assert load_catalogue(conn, [settings.course_catalogue, settings.course_catalogue_m7]) == 8   # Module 7
        assert conn.execute("SELECT count(*) FROM course_videos WHERE module = 'M7'").fetchone()[0] == 8

        gem = FakeGemini(bad={"1rMnzNZkIX0"})
        views = study(conn, gem, model="m", spend_limit=15, limit=3, parallel=2)
        # core modules first, in catalogue order: M1 (#1, #2), then M2 (#3, which fails its checks)
        assert [v.video["n"] for v in views] == [1, 2, 3]
        assert [bool(v.notes) for v in views] == [True, True, False] and "course_notes/1" in views[2].error
        assert gem.urls[0] == "https://www.youtube.com/watch?v=db5VkHBP3JI"
        assert total_spend(conn) == pytest.approx(0.05)

        # Re-running continues: done videos are skipped, the failed one is tried again.
        gem2 = FakeGemini()
        again = study(conn, gem2, model="m", spend_limit=15, limit=1)
        assert [v.video["n"] for v in again] == [3] and again[0].notes

        # The cap stops a run before a batch could pass it.
        capped = study(conn, FakeGemini(), model="m", spend_limit=total_spend(conn) + 0.01, limit=5, parallel=4)
        assert capped == []

        rows = {m: (total, done) for m, total, done, *_ in status(conn)}
        assert rows["M1"] == (2, 2) and rows["M2"][1] == 1

        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE course_notes SET error = 'x'")

    with as_login("render_t") as conn:
        counts = export(conn, tmp_path / "course")
    assert counts["M1"] == 2 and counts["M4"] == 3          # two M1 + one M2 lesson that also fit M4
    md = (tmp_path / "course" / "M1.md").read_text()
    assert "## #1 Welcome to Pixar in a Box" in md and "**Agent 3 (render)**" in md

    # Notes become reference context for the agents they apply to; a lesson with nothing for them stays out.
    with as_login("operator_t") as conn:
        rep = sync(conn, settings, HashEmbedder())
        assert rep.by_kind["course_note"] == 3
        hits, _ = search(conn, "render", "ease push-in camera move")
        assert "course:db5VkHBP3JI" in [h.ref for h in hits if not h.is_rule]
        assert all(not h.is_rule for h in hits if h.kind == "course_note")
        anywhere = [h.ref for st in ("script", "research", "render", "editorial_final")
                    for h in search(conn, st, "welcome pixar ease camera")[0]]
        assert "course:3Iu1Z0h1i1Y" not in anywhere
        hits, _ = search(conn, "course_reference", "ease camera")
        assert "course:3Iu1Z0h1i1Y" in [h.ref for h in hits]

    # A re-watch where Gemini never saw the video retires the earlier notes; a failed request does not.
    with as_login("render_t") as conn:
        unseen = study(conn, FakeGemini(unseen={"db5VkHBP3JI"}), model="m", spend_limit=15,
                       video_ids=["db5VkHBP3JI"], redo=True)
        assert unseen[0].notes is None and "couldn't load the video (1100 input tokens)" in unseen[0].error
        assert conn.execute("SELECT outcome FROM course_notes ORDER BY id DESC LIMIT 1").fetchone() == ("unwatched",)
        current = {r[0] for r in conn.execute("SELECT video_id FROM current_course_notes")}
        assert "db5VkHBP3JI" not in current and "3Iu1Z0h1i1Y" in current
        study(conn, FakeGemini(bad={"3Iu1Z0h1i1Y"}), model="m", spend_limit=15, video_ids=["3Iu1Z0h1i1Y"], redo=True)
        assert "3Iu1Z0h1i1Y" in {r[0] for r in conn.execute("SELECT video_id FROM current_course_notes")}

    with as_login("worker_t") as conn, pytest.raises(CourseError, match="not approved"):
        bad = tmp_path / "unapproved.yaml"
        bad.write_text("status: proposed\nvideos: []\n")
        load_catalogue(conn, bad)
