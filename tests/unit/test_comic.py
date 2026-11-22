"""The motion-comic layer: word-timed camera paths, effects, sound words, a real render."""
import shutil
import subprocess

import pytest

from app.config import REPO_ROOT, load_settings
from app.workers import comic as cm
from app.workers import live_render as lr

B = cm.ShotBeat


def test_camera_path_eases_from_one_state_to_the_next():
    panel = cm.ComicPanel((B(1.0, "push_to", (0.7, 0.3), "strong"), B(3.0, "jolt"), B(4.0, "pull_out", None, "gentle")))
    path = cm.camera_path(panel, 6.0)
    assert [round(s.z, 2) for s in path.steps] == [1.5, 1.05] and path.jolts == [3.0]
    assert path.state_at(0.5) == (cm.BASE_ZOOM, 0.5, 0.5)                       # still before the first beat
    z, cx, cy = path.state_at(2.5)
    assert (round(z, 2), cx, cy) == (1.5, 0.7, 0.3)                              # arrived and holding
    assert path.state_at(5.9)[0] == pytest.approx(cm.BASE_ZOOM)                 # pulled back out
    mid = path.state_at(1.0 + path.steps[0].seconds / 2)[0]
    assert cm.BASE_ZOOM < mid < 1.5                                              # in between, not a jump


def test_moves_never_run_into_the_next_beat():
    path = cm.camera_path(cm.ComicPanel((B(1.0, "push_to", (0.4, 0.4), "gentle"), B(1.5, "pan_to", (0.6, 0.6)))), 4)
    assert path.steps[0].start + path.steps[0].seconds <= 1.5


def test_a_spoken_phrase_sets_the_beat_time():
    lines = [("Peter dodges Flash's punch like it's nothing.", 10.0, 3.0)]
    assert cm.resolve_at("Flash's punch", lines, 10.0, 5.0, 0.0) == pytest.approx(3.0 * 2 / 7, abs=0.01)
    assert cm.resolve_at("not said", lines, 10.0, 5.0, 2.2) == 2.2


def test_sound_words_are_short_comic_lettering():
    assert cm.clean_sound_word("wham!") == "WHAM!"
    assert cm.clean_sound_word("kaboom-kaboom-kaboom") == "KABOOM-KABOO"
    assert cm.clean_sound_word("!") == "" and cm.clean_sound_word("a") == ""


def test_effects_sit_on_the_target_inside_the_safe_area():
    panel = cm.ComicPanel((B(1.0, "push_to", (0.95, 0.9), "medium", "impact_burst", "POW!"),))
    path = cm.camera_path(panel, 4.0)
    fx = cm.effects_for(panel, path, 20.0, 24.0)
    assert [f.kind for f in fx] == ["impact_burst", "sound_word"] and fx[1].text == "POW!"
    assert all(0.2 <= f.x <= 0.8 and 0.2 <= f.y <= 0.6 for f in fx) and fx[0].start > 21.0


needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")


@needs_ffmpeg
def test_word_timed_push_moves_then_holds(tmp_path):
    s = load_settings({"DATABASE_URL": "postgresql://x/y", "APP_ENV": "test", "STORAGE_BACKEND": "local"})
    path = cm.camera_path(cm.ComicPanel((B(0.5, "push_to", (0.7, 0.4), "strong"), B(1.6, "jolt"))), 2.4)
    out = lr.render_segment(s, REPO_ROOT / "tests/fixtures/kristen/inspecting_clue.png", "screen_setup", 2.4,
                            tmp_path / "seg.mp4", comic_path=path)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-vf", "scale=27:48,format=gray", "-f", "rawvideo",
                          "-"], capture_output=True, check=True).stdout
    size = 27 * 48
    f = [raw[i:i + size] for i in range(0, len(raw), size)]
    step = [sum(abs(a - b) for a, b in zip(f[i + 1], f[i])) / size for i in range(len(f) - 1)]
    assert max(step[:12]) < 0.3                       # still until the phrase at 0.5 s
    assert max(step[18:30]) > 1.0                     # the push
    assert max(step[38:47]) < 0.6 < max(step[48:56])  # settled, then the jolt at 1.6 s
    assert max(step[60:]) < 0.6                       # the jolt has died out by 2.0 s


@needs_ffmpeg
def test_sound_word_card_renders(tmp_path):
    out = cm.sound_word_png("ffmpeg", REPO_ROOT / "assets/fonts/Bangers-Regular.ttf", "WHAM!", tmp_path / "w.png")
    assert out.stat().st_size > 2000


@needs_ffmpeg
def test_comic_camera_runs_over_an_animated_clip(tmp_path):
    s = load_settings({"DATABASE_URL": "postgresql://x/y", "APP_ENV": "test", "STORAGE_BACKEND": "local"})
    clip = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=360x640:r=24:d=4", "-pix_fmt",
                    "yuv420p", str(clip)], check=True)
    path = cm.camera_path(cm.ComicPanel((B(0.5, "push_to", (0.5, 0.4), "strong"),)), 5.0)
    out = lr.render_segment(s, REPO_ROOT / "tests/fixtures/kristen/inspecting_clue.png", "screen_setup", 5.0,
                            tmp_path / "seg.mp4", clip=clip, comic_path=path)
    assert abs(lr.media_seconds(s, out) - 5.0) < 0.05          # 4 s clip, slowed to 4.6 s, last frame held
    assert "setpts=PTS*1.1500" in cm.clip_camera_filter(path, 5.0, 4.0)
