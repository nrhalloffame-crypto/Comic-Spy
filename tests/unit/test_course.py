"""Animation course Phase 2 without a database: catalogue, prompt and notes checks."""
import pytest
from pydantic import ValidationError

from app.config import REPO_ROOT
from app.control.course import CourseNotes, build_prompt, notes_markdown, read_catalogue

GOOD = {
    "lesson_title": "Storytelling with camera", "duration_seconds": 211,
    "summary": "Camera choices tell the audience how to feel; lens, movement and focus are story tools.",
    "key_ideas": [{"at": "0:45", "idea": "A slow push-in builds tension", "explanation": "It draws us closer."}],
    "for_comic_spy": {"agent2_storyboard": ["Mark the reveal panel for a slow push-in"],
                      "agent3_render": ["Ease into and out of every push-in"], "agent4_review": []},
    "also_fits_modules": ["M3", "reference", "M9"],
    "visual_examples": [{"at": "1:10", "shows": "the same shot with a wide and a long lens"}],
}


def test_the_approved_catalogue_reads_cleanly():
    vids = read_catalogue(REPO_ROOT / "data/course/pixar_in_a_box.yaml")
    assert len(vids) == 189 and len({v["video_id"] for v in vids}) == 189
    assert sum(v["length_s"] for v in vids) == 35472
    assert {v["module"] for v in vids} == {"M1", "M2", "M3", "M4", "M5", "M6", "reference"}
    assert vids[1]["video_id"] == "3Iu1Z0h1i1Y" and vids[1]["module"] == "M1"


def test_module_7_catalogue_reads_cleanly():
    """Host on location (Gate 1 approved 2026-11-22): eight tutorials from other creators, numbered after Pixar."""
    import re
    vids = read_catalogue(REPO_ROOT / "data/course/m7_host_staging.yaml")
    assert [v["n"] for v in vids] == list(range(190, 198)) and {v["module"] for v in vids} == {"M7"}
    assert all(re.fullmatch(r"[A-Za-z0-9_-]{11}", v["video_id"]) for v in vids)
    pixar = {v["video_id"] for v in read_catalogue(REPO_ROOT / "data/course/pixar_in_a_box.yaml")}
    assert not pixar & {v["video_id"] for v in vids} and all(v["length_s"] > 0 and v["topic"] for v in vids)
    walk = next(v for v in vids if v["channel"] == "Animation Mentor")
    prompt = build_prompt(walk)
    assert "a free tutorial by Animation Mentor" in prompt and "Pixar in a Box ·" not in prompt
    assert "M7 (Host on location)" in prompt and "walks through the" in prompt
    assert "Pixar in a Box ·" in build_prompt({**walk, "channel": "Khan Academy", "module": "M3"})


def test_catalogue_without_video_ids_is_refused(tmp_path):
    from app.control.course import CourseError
    p = tmp_path / "c.yaml"
    p.write_text("status: approved\nmodule: M7\nvideos:\n  - {n: 1, id: null, title: t, channel: c, length: '1:00', "
                 "section: s}\n")
    with pytest.raises(CourseError, match="no YouTube ID"):
        read_catalogue(p)


def test_unapproved_catalogue_is_refused(tmp_path):
    from app.control.course import CourseError
    p = tmp_path / "c.yaml"
    p.write_text("status: proposed\nvideos: []\n")
    with pytest.raises(CourseError, match="not approved"):
        read_catalogue(p)


def test_notes_are_checked_and_long_quotes_removed():
    n = CourseNotes.model_validate(GOOD)
    assert n.also_fits_modules == ["M3"]                      # unknown and 'reference' dropped
    long = dict(GOOD, summary='He says "this is a very long line that keeps going on and on" today, fine.')
    assert "[quote removed]" in CourseNotes.model_validate(long).summary
    with pytest.raises(ValidationError):
        CourseNotes.model_validate(dict(GOOD, key_ideas=[{"at": "about a minute in", "idea": "x y z"}]))
    with pytest.raises(ValidationError):
        CourseNotes.model_validate(dict(GOOD, key_ideas=[]))


def test_prompt_names_the_lesson_and_the_students():
    p = build_prompt({"title": "Depth of field", "topic": "Virtual Cameras", "section": "Virtual Cameras",
                      "module": "M4"})
    assert '"Depth of field" (Pixar in a Box · Virtual Cameras' in p and "M4 (Virtual Cameras)" in p
    assert "Agent 3 renders" in p and "never quote more than 8" in p


def test_markdown_export_shows_each_agent_section():
    md = notes_markdown([{"n": 82, "video_id": "i8qDk9gzGg8", "title": "Storytelling with camera",
                          "topic": "Virtual Cameras", "section": "Virtual Cameras", "module": "M4",
                          "notes": CourseNotes.model_validate(GOOD).model_dump()}])
    assert "## #82 Storytelling with camera" in md and "watch?v=i8qDk9gzGg8" in md
    assert "**Agent 3 (render)**" in md and "**Agent 4 (review)**" not in md and "Also fits: M3" in md


def test_too_many_examples_are_trimmed_not_failed():
    """#120 failed with 9 visual examples; the first 8 are kept instead."""
    many = {**GOOD, "visual_examples": [{"at": f"0:{i:02d}", "shows": f"demo {i}"} for i in range(9)],
            "key_ideas": GOOD["key_ideas"] * 13}
    notes = CourseNotes.model_validate(many)
    assert len(notes.visual_examples) == 8 and notes.visual_examples[-1].shows == "demo 7"
    assert len(notes.key_ideas) == 12


def test_a_viewing_without_the_video_keeps_no_notes():
    """#190: Gemini answered from memory (~1,000 input tokens, prompt only); nothing is kept."""
    from app.adapters.vertex import GeminiResult
    from app.control.course import MIN_VIDEO_TOKENS, _watch

    class Gem:
        def __init__(self, tokens):
            self.tokens = tokens

        def json_from_video(self, model, url, prompt, max_tokens=8192):
            return GeminiResult(GOOD, self.tokens, 900, 0.004, model)

    v = {"video_id": "MUtRnMMOTmo", "n": 190, "title": "t", "topic": "s", "section": "s", "module": "M7",
         "channel": "Okay Samurai", "length_s": 60}
    blind = _watch(Gem(1100), "m", v)
    assert blind.unwatched and blind.notes is None and "couldn't load the video" in blind.error
    seen = _watch(Gem(MIN_VIDEO_TOKENS + 5000), "m", v)
    assert seen.notes and not seen.unwatched and seen.error is None
