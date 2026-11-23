"""Practice runs and the new motion without a database: plan checks, grading, eased moves, settling cues."""
import shutil
import subprocess

import pytest

from app.config import REPO_ROOT, load_settings
from app.control.practice import (
    PLAN_SCHEMA,
    cards_text,
    check_plan,
    comic_from,
    load_cards,
    parse_grade,
    plan_prompt,
)
from app.workers import comic as cm
from app.workers import live_render as lr

PANELS = [{"panel_id": p, "has_depth_layers": False, "narration": n} for p, n in (
    ("P1", "Peter dodges Flash's punch like it's nothing."), ("P2", "In the film, Flash swings and misses."),
    ("P3", "In Amazing Fantasy #15, from 1962, Peter gets his powers."), ("P4", "Flash Thompson is in the same issue."),
    ("P5", "Peter and Flash's debut are ingrained together."))]


def beat(on, camera="push_to", target="Flash's fist", **kw):
    return {"on_words": on, "camera": camera, "target": target, "strength": "medium", "effect": "none",
            "sound_word": "", **kw}


def plan(**over):
    base = {"P1": [beat("dodges")], "P2": [beat("Flash swings", effect="speed_lines"), beat("misses", "jolt", "centre")],
            "P3": [beat("Amazing Fantasy #15", target="the comic cover")],
            "P4": [beat("Flash Thompson", target="Flash", effect="impact_burst", sound_word="WHAM!")],
            "P5": [beat("ingrained together", "pull_out", "centre")]}
    base.update(over)
    chars = [{"who": "the teen in glasses", "motion": "leans back as the fist sweeps past, then straightens"}]
    return {"panels": [{"panel_id": p, "transition_in": "slide_left", "beats": b, "feel": "f", "cards_applied": [],
                        "characters": chars, "clip_seconds": 8} for p, b in base.items()]}


def test_m3_cards_load_and_brief_by_id():
    cards = load_cards("M3")
    assert [c["id"] for c in cards] == [f"C-M3-{i:02d}" for i in range(1, 13)]
    text = cards_text(cards)
    assert "[C-M3-07] (course card) A beat of stillness before the reveal" in text and "Agent 4 checks:" in text


def test_plan_checks():
    assert check_plan(plan(), PANELS) == []
    bad = check_plan(plan(P1=[beat("somewhere else")]), PANELS)
    assert any("isn't in this panel's narration" in p for p in bad)
    assert any("needs a target" in p for p in check_plan(plan(P3=[beat("Peter gets", target="centre")]), PANELS))
    many = [beat("Flash", sound_word="POW!")]
    assert any("at most 3 sound words" in p for p in check_plan(
        plan(P1=[beat("dodges", sound_word="ZIP!")], P2=many, P3=[beat("Peter", sound_word="ZAP!")]), PANELS))
    fx = [beat("Flash", effect="speed_lines"), beat("swings", effect="impact_burst"), beat("misses", effect="speed_lines")]
    assert any("at most two effects" in p for p in check_plan(plan(P2=fx), PANELS))
    lazy = plan()
    lazy["panels"][2]["characters"] = [{"who": "the blond teen", "motion": "moves"}]
    assert any("natural movement" in p for p in check_plan(lazy, PANELS))
    comic = comic_from(plan(), {("P4", "Flash"): (0.6, 0.3)})
    assert comic["P4"].beats[0] == cm.ShotBeat(0.0, "push_to", (0.6, 0.3), "medium", "impact_burst", "WHAM!",
                                               "Flash Thompson")
    assert comic["P1"].beats[0].target is None and comic["P2"].transition_in == "slide_left"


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


def test_veo_prompt_and_clip_check():
    from app.adapters.vertex import GeminiResult
    from app.control.practice import check_clip, veo_prompt

    p = veo_prompt({"characters": [{"who": "Peter", "motion": "leans back as the fist sweeps past."},
                                   {"who": "Flash", "motion": "follows through and stumbles"}]})
    assert "camera holds completely still" in p and p.endswith("Peter: leans back as the fist sweeps past. "
                                                               "Flash: follows through and stumbles.")

    class G:
        def __init__(self, data):
            self.data = data

        def json_from_media(self, model, data, mime, prompt, max_tokens=8192):
            assert mime == "video/mp4" and "warps" in prompt
            return GeminiResult(self.data, 5000, 30, 0.002, model)

    clip = REPO_ROOT / "tests/fixtures/kristen/inspecting_clue.png"   # any bytes: the check is mocked
    assert check_clip(G({"ok": True, "problems": []}), "m", clip) == (True, [], 0.002)
    ok, problems, _ = check_clip(G({"ok": True, "problems": ["0:03 glasses bend"]}), "m", clip)
    assert not ok and problems == ["0:03 glasses bend"]


def test_kristen_walks_through_panels_she_isnt_drawn_in():
    from app.control.practice import comic_checks, host_panels

    drawn = {"P1", "P5"}
    panels = [{**p, "kristen_in_art": p["panel_id"] in drawn} for p in PANELS]
    walk = {"appears": True, "enter_from": "right", "stop_at": "left", "stop_pose": "inspecting_clue",
            "keep_clear": "the comic cover",
            "action": "walks in along the bottom edge, points a paw at the spider-logo cover as it is named, then sits"}
    off = {"appears": False, "enter_from": "none", "stop_at": "none", "stop_pose": "none", "action": "",
           "keep_clear": ""}
    hold = [beat("Amazing Fantasy #15", "hold", "centre")]

    def staged(**over):
        pl = plan(P2=[beat("Flash swings", "hold", "centre")], P3=hold, P4=[beat("Flash Thompson", "hold", "centre")])
        for p in pl["panels"]:
            p["host"] = walk if p["panel_id"] not in drawn else off
            p.update(over.get(p["panel_id"], {}))
        return pl

    good = staged()
    assert check_plan(good, panels) == [] and host_panels(good) == {"P2", "P3", "P4"}
    assert any("walks through it" in x for x in check_plan(staged(P3={"host": off}), panels))
    assert any("host.appears must be false" in x for x in check_plan(staged(P1={"host": walk}), panels))
    assert any("camera hold" in x for x in check_plan(staged(P3={"beats": [beat("Amazing Fantasy #15")]}), panels))
    vague = {**walk, "action": "walks"}
    assert any("host.action" in x for x in check_plan(staged(P2={"host": vague}), panels))
    unstaged = {**walk, "stop_pose": "none"}
    assert any("stop_pose" in x for x in check_plan(staged(P2={"host": unstaged}), panels))
    assert check_plan(plan(), PANELS) == []          # an older context (no kristen_in_art) has no host rules
    assert [c["id"] for c in comic_checks(good)][-1] == "COMIC-5" and len(comic_checks(plan())) == 4


def test_module_7_cards_build_on_m3():
    from app.control.practice import cards_text, load_cards

    cards = load_cards("M7")
    ids = [c["id"] for c in cards]
    assert ids[:12] == [f"C-M3-{i:02d}" for i in range(1, 13)] and ids[12:] == [f"C-M7-{i:02d}" for i in range(1, 11)]
    for c in cards[12:]:
        assert c["title"] and c["principle"] and c["do"]["agent2"] and c["do"]["agent3"] and c["check"]
        assert c["done_wrong"] and c["sources"] and "#190" not in c["sources"]   # #190 was never watched
    assert "[C-M7-01] (course card) Kristen walks like a cat" in cards_text(cards)


def test_veo_never_gets_a_name():
    """CS-001: Veo refused every Kristen shot whose prompt named the comic's characters and titles."""
    from app.control.practice import fall_back, protected_names, scrub

    names = protected_names(PANELS)
    assert {"Peter", "Flash", "Amazing", "Fantasy", "Thompson"} <= names and "Kristen" not in names
    assert "In" not in names and "The" not in names
    named = plan()                       # a name never fails the plan (Kristen's walk text never goes to Veo);
    named["panels"][1]["characters"] = [{"who": "Flash", "motion": "swings at Peter Parker"}]
    assert check_plan(named, PANELS) == []   # it is scrubbed before Veo instead
    assert scrub("Flash swings at Peter's chin; Flashy stays", names) == \
        "the character swings at the character's chin; Flashy stays"
    walk = plan(P2=[beat("Flash swings", "hold", "Flash's fist")])
    back = fall_back(walk, {"P2"})
    p2 = next(p for p in back["panels"] if p["panel_id"] == "P2")
    assert p2["beats"][0]["camera"] == "push_to" and p2["beats"][0]["strength"] == "gentle"
    assert fall_back(walk, set()) is walk


def test_render_walks_kristen_retries_veo_and_falls_back(monkeypatch, tmp_path):
    """After CS-001 M7 (Veo warped Kristen, walked her upright and refused panels): Kristen walks through her
    panels as a cut-out, stopping clear of the evidence; with Veo on, names never reach it and a warped clip gets
    one calmer try; a Kristen panel whose walk fails gets gentle camera moves instead of holds."""
    import types

    import app.control.clips as clips_mod
    import app.control.depth as depth_mod
    import app.control.practice as pr
    from app.adapters.vertex import GeminiResult
    from app.control.clips import ClipOutcome

    sb = types.SimpleNamespace(
        panels=[types.SimpleNamespace(panel_id=p, illustration_direction=f"art of {p}") for p in ("P1", "P2", "P3")],
        beats=[types.SimpleNamespace(beat_id=f"B{i}", panel_id=p, voiceover=v)
               for i, (p, v) in enumerate((("P1", "Peter dodges Flash's punch."), ("P2", "Flash swings and misses."),
                                           ("P3", "Peter Parker gets his powers.")))])
    cues = [types.SimpleNamespace(beat_id=b) for b in ("B0", "B1", "B2")]
    (tmp_path / "a.png").write_bytes(b"png")
    monkeypatch.setattr(depth_mod, "preview_inputs",
                        lambda conn, store, code, tmp: (sb, {p.panel_id: tmp_path / "a.png" for p in sb.panels}, {},
                                                        [], cues))
    sent, walks = [], []

    def fake_make_clips(conn, store, animate, *, panels, prompts, **kw):
        sent.append((panels[0], prompts[panels[0]]))
        return [ClipOutcome(panels[0], 0.8, asset_key=f"{panels[0]}-{len(sent)}")]
    monkeypatch.setattr(clips_mod, "make_clips", fake_make_clips)

    def fake_walk(ffmpeg, art, walk, out):
        walks.append(walk)
        if len(walks) == 2:
            raise pr.hw.HostWalkError("no ffmpeg")
        out.write_bytes(b"walk")
        return out
    monkeypatch.setattr(pr.hw, "render_walk", fake_walk)
    seen = {}

    def fake_render(settings, sb_, panels, audio, cues_, tmp, name, clips, comic):
        seen.update(cues=[c.beat_id for c in cues_], clips=sorted(clips), comic=comic)
        out = tmp / "out.mp4"
        out.write_bytes(b"mp4")
        return out, None, types.SimpleNamespace(passed=True), types.SimpleNamespace(total=30.0)
    monkeypatch.setattr(pr.lr, "render_animatic", fake_render)

    class Gem:
        qa = 0

        def json_from_media(self, model, data, mime, prompt):
            Gem.qa += 1
            bad = Gem.qa == 1                  # P1's first clip warps; its calmer try passes
            return GeminiResult({"ok": not bad, "problems": ["face warps at 0:02"] if bad else []}, 1, 1, 0.01, model)

        def json_from_image(self, model, data, mime, prompt):     # the evidence sits left of centre
            return GeminiResult({"found": True, "box": [0.15, 0.4, 0.2, 0.2]}, 1, 1, 0.01, model)

    walk = {"appears": True, "enter_from": "right", "stop_at": "left", "stop_pose": "inspecting_clue",
            "keep_clear": "the fist", "action": "walks in along the bottom edge, stops beside the fist and leans in"}
    off = {"appears": False, "enter_from": "none", "stop_at": "none", "stop_pose": "none", "action": "",
           "keep_clear": ""}
    p1 = {"panel_id": "P1", "transition_in": "cut", "host": off, "clip_seconds": 6,
          "characters": [{"who": "Kristen", "motion": "glances at Peter"}],
          "beats": [beat("Peter dodges", "push_to", "the fist")]}
    hosts = [{"panel_id": pid, "transition_in": "cut", "host": walk, "clip_seconds": 8,
              "characters": [{"who": "the blond teen", "motion": "swings"}],
              "beats": [beat("swings", "hold", "the fist")]} for pid in ("P2", "P3")]
    plan = {"panels": [p1, *hosts]}

    class Conn:
        def execute(self, sql, params=()):
            if "FROM episodes" in sql:
                return types.SimpleNamespace(fetchone=lambda: (1,))
            if "FROM course_practice" in sql:
                return types.SimpleNamespace(fetchone=lambda: (7, 1, plan, None))
            if "FROM assets" in sql:
                return types.SimpleNamespace(fetchone=lambda: (f"obj/{params[0]}",))
            return types.SimpleNamespace(fetchone=lambda: None)

    class Store:
        def fetch(self, key, dest):
            dest.write_bytes(b"clip")
            return dest

    settings = types.SimpleNamespace(render_tmp_dir=tmp_path / "tmp", app_env=types.SimpleNamespace(value="test"),
                                     video_model="veo", video_usd_per_second=0.1, video_spend_limit_usd=20,
                                     reference_model="gem", ffmpeg_bin="ffmpeg")
    out = pr.render_practice(Conn(), Store(), settings, episode_code="CS-001", module="M7", out_dir=tmp_path / "o",
                             gemini=Gem(), animate=object())

    assert [pid for pid, _ in sent] == ["P1", "P1"]                      # Veo only for P1: Kristen walks P2, P3
    assert sent[1][1].startswith(pr.CALMER) and not any("Peter" in x or "Flash" in x for _, x in sent)
    assert walks[0] == pr.hw.Walk("right", "right", "inspecting_clue")  # moved off the evidence (left of centre)
    assert any("stops right instead of left" in n for n in out["notes"])
    assert out["kristen_walked"] == ["P2"] and seen["clips"] == ["P1", "P2"]
    assert seen["cues"] == ["B0", "B1", "B2"]                            # her art is the panel's own: cues stay
    assert seen["comic"]["P3"].beats[0].camera == "push_to" and seen["comic"]["P2"].beats[0].camera == "hold"

    sent.clear()
    walks.clear()
    pr.render_practice(Conn(), Store(), settings, episode_code="CS-001", module="M7", out_dir=tmp_path / "o",
                       gemini=Gem(), animate=None)
    assert sent == [] and len(walks) == 2                                # Veo off by default: no clips


def test_walk_timeline_paces_steps_to_distance():
    import itertools

    from app.workers import host_walk as hw

    _, frames = hw.timeline(hw.Walk("right", "left", "inspecting_clue"))
    walking = [f for f in frames if f[1].startswith("walk_left")]
    xs = [f[2] for f in walking]
    assert all(b < a for a, b in itertools.pairwise(xs))                       # always moving left, never back
    steps = [a - b for a, b in itertools.pairwise(xs)]
    assert steps[-1] < steps[len(steps) // 3] / 2                        # slows into the stop
    assert {f[1] for f in walking} == {"walk_left_extended", "walk_left_passing"}
    last = frames[-1]
    assert last[1] == "inspecting_clue" and last[5] is True              # faces left: the way she walked
    assert abs(last[2] - hw.STOPS["left"] * hw.WIDTH) < 1 and last[3] == hw.GROUND_Y
    assert all(f[1] == "" for f in frames if f[0] < 0.3)                 # off-screen as the panel opens
    _, toward = hw.timeline(hw.Walk("background", "centre", "seated_front"))
    sizes = [f[4] for f in toward if f[1].startswith("walk_toward")]
    assert sizes[0] < 0.6 and sizes == sorted(sizes) and toward[-1][5] is False
    with pytest.raises(hw.HostWalkError):
        hw.timeline(hw.Walk("left", "middle", "speaking"))


def test_walk_clip_renders(tmp_path):
    import shutil
    import subprocess

    from app.workers import host_walk as hw

    Image = pytest.importorskip("PIL.Image")        # Pillow and ffmpeg are in the render image only
    if not shutil.which("ffmpeg"):
        pytest.skip("no ffmpeg")
    art = tmp_path / "art.png"
    Image.new("RGB", (768, 1344), (30, 40, 90)).save(art)
    out = hw.render_walk("ffmpeg", art, hw.Walk("left", "right", "speaking"), tmp_path / "walk.mp4")
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries",
                            "stream=width,height,nb_frames", "-of", "csv=p=0", str(out)],
                           capture_output=True, text=True, check=True).stdout.strip()
    w, h, n = probe.split(",")
    assert (int(w), int(h)) == (1080, 1920) and int(n) == len(hw.timeline(hw.Walk("left", "right", "speaking"))[1])
