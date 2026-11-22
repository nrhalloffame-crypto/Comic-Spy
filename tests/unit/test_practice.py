"""Practice runs and the new motion without a database: plan checks, grading, eased moves, settling cues."""
import shutil
import subprocess

import pytest

from app.config import REPO_ROOT, load_settings
from app.control.practice import (
    PLAN_SCHEMA,
    cards_text,
    check_plan,
    load_cards,
    motions_from,
    parse_grade,
    plan_prompt,
)
from app.workers import live_render as lr

PANELS = [{"panel_id": p, "has_depth_layers": p in ("P2", "P3")} for p in ("P1", "P2", "P3", "P4", "P5")]


def plan(**over):
    base = {"move": "push_in", "strength": "medium", "direction": "none", "ease": "ease_in_out",
            "still_beat_s": 0, "settle_s": 0.6, "cue_style": "snap", "target": "centre", "clip_direction": "",
            "clip_seconds": 0, "line_of_action": "none", "feel": "calm",
            "cards_applied": ["C-M3-01"]}
    return {"panels": [{**base, "panel_id": p, **over.get(p, {})} for p in ("P1", "P2", "P3", "P4", "P5")]}


def test_m3_cards_load_and_brief_by_id():
    cards = load_cards("M3")
    assert [c["id"] for c in cards] == [f"C-M3-{i:02d}" for i in range(1, 13)]
    text = cards_text(cards)
    assert "[C-M3-07] (course card) A beat of stillness before the reveal" in text and "Agent 4 checks:" in text


def test_plan_checks():
    assert check_plan(plan(), PANELS) == []
    assert any("parallax needs depth" in p for p in check_plan(plan(P1={"move": "parallax"}), PANELS))
    assert any("settle_s" in p for p in check_plan(plan(P4={"settle_s": 3}), PANELS))
    bad = plan()
    bad["panels"] = bad["panels"][:4]
    assert any("P1-P5 exactly once" in p for p in check_plan(bad, PANELS))
    m = motions_from(plan(P4={"strength": "strong", "still_beat_s": 0.4}), {"P4": (0.6, 0.3)})
    assert m["P4"] == lr.Motion("push_in", "strong", "none", "ease_in_out", 0.4, 0.6, "snap", (0.6, 0.3))
    assert m["P1"].target is None
    clip = {"move": "clip", "clip_seconds": 6, "clip_direction": "Peter leans back as the fist sweeps past"}
    assert check_plan(plan(P2=clip, P4=clip), PANELS) == []
    assert any("at most 2 clip" in p for p in check_plan(plan(P1=clip, P2=clip, P4=clip), PANELS))
    assert any("clip_seconds must be 4, 6 or 8" in p for p in check_plan(plan(P2={**clip, "clip_seconds": 5}), PANELS))
    assert any("must be 0 unless" in p for p in check_plan(plan(P3={"clip_seconds": 4}), PANELS))


def test_plan_schema_fits_structured_outputs():
    from app.adapters.models import strict_schema
    from app.knowledge.report import with_summary
    assert strict_schema(with_summary(PLAN_SCHEMA))["properties"]["panels"]["items"]["additionalProperties"] is False


def test_feedback_from_agent4_reaches_the_redo():
    p = plan_prompt({"code": "CS-001", "revision": 3, "topic": "t"},
                    [{"panel_id": "P4", "purpose": "comparison_reveal", "seconds": 7, "has_depth_layers": False,
                      "narration": "n", "art": "a", "framing": "f", "cues": ["circle"]}],
                    {"cards": [{"id": "C-M3-07", "status": "fail", "note": "no pause before the reveal"},
                               {"id": "C-M3-01", "status": "pass", "note": "ok"}], "top_fixes": ["pause P4"]},
                    None, None)
    assert "[C-M3-07] fail: no pause before the reveal" in p and "C-M3-01" not in p and "pause P4" in p


def test_grade_counts_and_missing_cards_fail():
    ids = ["C-M3-01", "C-M3-02", "C-M3-11"]
    g = parse_grade({"cards": [{"id": "C-M3-01", "status": "pass", "note": "smooth", "at": "0:04"},
                               {"id": "C-M3-11", "status": "not_applicable", "note": "no clips", "at": None}],
                     "summary": "s", "top_fixes": ["a", "b", "c", "d"]}, ids)
    assert [c["status"] for c in g["cards"]] == ["pass", "fail", "not_applicable"]
    assert (g["passed"], g["graded"], g["result"]) == (1, 2, "redo") and len(g["top_fixes"]) == 3


def test_a_pass_must_also_beat_the_current_cut():
    ids = ["C-M3-01"]
    ok = {"cards": [{"id": "C-M3-01", "status": "pass", "note": "n"}]}
    assert parse_grade({**ok, "improvement": "same"}, ids, compared=True)["result"] == "redo"
    assert parse_grade({**ok, "improvement": "better"}, ids, compared=True)["result"] == "pass"
    assert parse_grade(ok, ids, compared=True)["improvement"] == "same"


def test_target_found_and_not_found():
    from app.control.practice import locate_target

    class G:
        def __init__(self, data):
            self.data = data

        def json_from_image(self, model, image, mime, prompt):
            from app.adapters.vertex import GeminiResult
            assert "Flash's fist" in prompt
            return GeminiResult(self.data, 1000, 20, 0.001, model)

    img = REPO_ROOT / "tests/fixtures/kristen/inspecting_clue.png"
    assert locate_target(G({"found": True, "box": [0.5, 0.2, 0.2, 0.1]}), "m", img, "Flash's fist") == ((0.6, 0.25), 0.001)
    assert locate_target(G({"found": False}), "m", img, "Flash's fist")[0] is None


def test_ease_waits_moves_and_settles():
    e = lr.ease_expr(lr.Motion(still_beat=0.4, settle=0.7), 90)
    assert e.startswith("(clip((on-12.00)/57.00,0,1))")
    squeezed = lr.ease_expr(lr.Motion(still_beat=2, settle=2), 60)   # move keeps at least 40% of the panel
    assert "/24.00" in squeezed and "on-18.00" in squeezed


needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")


@needs_ffmpeg
def test_planned_push_in_is_still_then_smooth_then_still(tmp_path):
    s = load_settings({"DATABASE_URL": "postgresql://x/y", "APP_ENV": "test", "STORAGE_BACKEND": "local"})
    panel = REPO_ROOT / "tests/fixtures/kristen/inspecting_clue.png"
    out = lr.render_segment(s, panel, "comparison_reveal", 2.0, tmp_path / "seg.mp4",
                            motion=lr.Motion(strength="strong", direction="right", still_beat=0.3, settle=0.5))
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-vf", "scale=54:96,format=gray", "-f", "rawvideo",
                          "-"], capture_output=True, check=True).stdout
    size = 96 * 54
    f = [raw[i:i + size] for i in range(0, len(raw), size)]
    step = [sum(abs(a - b) for a, b in zip(f[i + 1], f[i])) / size for i in range(len(f) - 1)]
    assert max(step[:8]) < 0.05 and max(step[-12:]) < 0.1    # still beat, then settled before the cut
    assert max(step[15:40]) > 0.3                            # and moving in between
    assert lr.segment_filter("question", 60, False).startswith("[0:v]scale=1350")   # no plan: unchanged


@needs_ffmpeg
def test_aimed_push_in_travels_to_its_target(tmp_path):
    s = load_settings({"DATABASE_URL": "postgresql://x/y", "APP_ENV": "test", "STORAGE_BACKEND": "local"})
    panel = tmp_path / "half.png"     # left half black, right half white: aiming right should whiten the frame
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=540x1920", "-f", "lavfi", "-i",
                    "color=c=white:s=540x1920", "-filter_complex", "hstack", "-frames:v", "1", str(panel)], check=True)
    out = lr.render_segment(s, panel, "comparison_reveal", 1.0, tmp_path / "aim.mp4",
                            motion=lr.Motion("push_in", "strong", target=(0.8, 0.5), settle=0.3))
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-vf", "scale=27:48,format=gray", "-f", "rawvideo",
                          "-"], capture_output=True, check=True).stdout
    size = 27 * 48
    lum = [sum(raw[i:i + size]) / size for i in range(0, len(raw), size)]
    assert 110 < lum[0] < 145 and lum[-1] > 165              # starts on the whole panel, ends nearer the target


@needs_ffmpeg
def test_snap_cue_overshoots_then_settles(tmp_path):
    sz = lr.cue_scale_expr(1.0, "snap")
    graph = (f"[1:v]format=rgba,scale=w='400*({sz})':h='400*({sz})':eval=frame[o];"
             f"[0:v][o]overlay=x=540-w/2:y=960-h/2:eval=frame:enable='between(t,1,2.5)',format=gray,scale=108:192[v]")
    raw = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=1080x1920:r=30:d=2",
                          "-loop", "1", "-framerate", "30", "-t", "2", "-i", str(REPO_ROOT / "assets/overlays/ring.png"),
                          "-filter_complex", graph, "-map", "[v]", "-f", "rawvideo", "-"],
                         capture_output=True, check=True).stdout
    size = 192 * 108
    ink = [sum(raw[i:i + size]) / size for i in range(0, len(raw), size)]
    peak = max(ink[30:40])
    assert peak > ink[45] > ink[29]                          # grows past full size, settles back
