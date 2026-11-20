"""Reference Library rules against the database: workers propose, editors decide once."""
import pytest

psycopg = pytest.importorskip("psycopg")


def test_reference_moment_review_rules(migrated, logins, tmp_path):
    from app.adapters.vertex import GeminiResult
    from app.config import REPO_ROOT
    from app.control import references as refs

    good = {"video_title": "t", "style_guide": {"hook_pattern": "question", "narration_pace": "fast",
                                                "sentence_style": "short", "caption_style": "bold",
                                                "ending_pattern": "callback"},
            "moments": [{"start": f"0:0{i}", "end": f"0:0{i + 1}", "format_ids": ["F01", "F02"],
                         "evidence_type": "quick motion", "setup": "s", "reveal": "r", "cue": "circle",
                         "hold_timing": "1s", "technique": "t", "when_it_helps": "w"} for i in range(3)]}

    class Gem:
        def json_from_video(self, model, url, prompt):
            return GeminiResult(good, 900, 100, 0.002, model)

    with psycopg.connect(logins["worker_t"], autocommit=True) as conn:
        out = refs.study(conn, Gem(), model="gemini-2.5-flash", playbook=REPO_ROOT / "FORMAT_PLAYBOOK.md",
                         only=["CS-REF-04"], max_cost=1.0)
        assert out[0].moments == 3
        # a second study of the same Short continues the numbering
        refs.study(conn, Gem(), model="m", playbook=REPO_ROOT / "FORMAT_PLAYBOOK.md", only=["CS-REF-04"], max_cost=1)
        ids = refs.proposed_ids(conn, "CS-REF-04")
        assert ids == [f"CS-REF-04-M0{i}" for i in range(1, 7)]
        with pytest.raises(psycopg.errors.InsufficientPrivilege):   # workers can't decide
            conn.execute("UPDATE reference_moments SET status = 'approved' WHERE ref_id = 'CS-REF-04-M01'")

    with psycopg.connect(logins["editor_t"], autocommit=True) as conn:
        assert refs.decide(conn, ["CS-REF-04-M01", "CS-REF-04-M02"], "approved") == ["CS-REF-04-M01", "CS-REF-04-M02"]
        with pytest.raises(refs.ReferenceError, match="needs --note"):
            refs.decide(conn, ["CS-REF-04-M03"], "rejected")
        refs.decide(conn, ["CS-REF-04-M03"], "rejected", "the cue is off-screen")
        with pytest.raises(refs.ReferenceError, match="already approved"):
            refs.decide(conn, ["CS-REF-04-M01"], "rejected", "changed my mind")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):   # only the decision columns are writable
            conn.execute("UPDATE reference_moments SET technique = 'x' WHERE ref_id = 'CS-REF-04-M04'")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("DELETE FROM reference_moments WHERE ref_id = 'CS-REF-04-M04'")
        row = conn.execute("SELECT decided_by, review_method FROM reference_moments WHERE ref_id = 'CS-REF-04-M01'"
                           ).fetchone()
        assert row == ("editor_t", "ai_timestamped_breakdown")
        approved = [m["ref_id"] for m in refs.list_moments(conn, "approved")]
        assert approved == ["CS-REF-04-M01", "CS-REF-04-M02"]
        guides = refs.latest_guides(conn)
        assert [g["source_id"] for g in guides] == ["CS-REF-04"] and guides[0]["guide"]["style_guide"]["hook_pattern"]
