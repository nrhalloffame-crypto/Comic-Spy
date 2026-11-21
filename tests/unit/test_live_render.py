"""Live animatic pieces without a database: timing, captions, cue placement and a real FFmpeg render."""
import shutil
import struct
import zlib

import pytest

from app.adapters.vertex import pcm_to_wav
from app.workers import live_render as lr


def _sb():
    from app.workers.fixtures import storyboard
    return storyboard("CS-001", 1, "Spider-Man", 1, "v1.11")


def solid_png(w=90, h=160, rgb=(70, 90, 140)) -> bytes:
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def test_timeline_keeps_slots_and_stretches_for_long_lines():
    sb = _sb()
    spans = {b.beat_id: b.short.end - b.short.start for b in sb.beats}
    long = {b.beat_id: 1.0 for b in sb.beats} | {"B02": spans["B02"] + 2.0}
    tl = lr.plan_timeline(sb, long)
    assert tl.beats["B01"] == (0.0, spans["B01"])
    assert tl.beats["B02"][1] - tl.beats["B02"][0] == pytest.approx(spans["B02"] + 2.0 + lr.PAD_AFTER_LINE)
    starts = [tl.beats[b][0] for b in ("B01", "B02", "B03", "B04", "B05")]
    assert starts == sorted(starts)
    assert tl.total == pytest.approx(sum(spans.values()) + 2.0 + lr.PAD_AFTER_LINE + lr.FINAL_HOLD)
    assert tl.panels["P5"][1] == tl.total


def test_captions_fit_two_lines_and_cover_the_line():
    text = "Flash Thompson is in that same issue, in his first appearance. Peter's powers and Flash's debut share one issue."
    cues = lr.caption_cues(text, 10.0, 7.5)
    assert cues[0][0] == 10.0 and cues[-1][1] == pytest.approx(17.5)
    assert " ".join(c[2].replace("\n", " ") for c in cues) == text
    for s, e, card in cues:
        lines = card.split("\n")
        assert len(lines) <= 2 and all(len(line) <= lr.CAPTION_CHARS or " " not in line for line in lines)
        assert e > s
    assert all(cues[i][1] <= cues[i + 1][0] + 1e-6 for i in range(len(cues) - 1))


def test_reconstruction_tag_only_on_screen_comic_and_reveal():
    sb = _sb()
    assert [lr.reconstruction_tag(p) is not None for p in sb.panels] == [False, True, True, True, False]


def test_labels_break_at_separators():
    assert lr.wrap_label("Comic · Amazing Fantasy #15 (Earth-616) · Illustrated reconstruction") == [
        "Comic · Amazing Fantasy #15 (Earth-616)", "Illustrated reconstruction"]
    assert lr.wrap_label("Screen · Spider-Man (2002)") == ["Screen · Spider-Man (2002)"]


def test_word_time_and_cue_parsing():
    sb = _sb()
    beat = sb.beats[0].model_copy(update={"voiceover": "Peter dodges Flash's punch, so how far back does this go?",
                                          "graphic_instructions": "A red arrow points at the fist."})
    assert lr.wants_cue(beat) and not lr.wants_cue(sb.beats[1])
    assert lr.word_time(beat.voiceover, "dodges", 0.0, 5.0) == pytest.approx(5.0 / 11, abs=1e-3)
    data = {"cues": [{"cue": "arrow", "target": "fist", "box_2d": [400, 300, 600, 500], "anchor_word": "dodges",
                      "label": "Rivalry"},
                     {"cue": "sparkle", "box_2d": [0, 0, 10, 10]},             # unknown cue: dropped
                     {"cue": "circle", "box_2d": [500, 500, 500, 600]}]}       # empty box: dropped
    cues = lr.parse_cues(data, beat, 0.0, 5.0, 4.0)
    assert len(cues) == 1
    c = cues[0]
    assert c.kind == "arrow" and c.label == "Rivalry" and c.box == pytest.approx((0.3, 0.4, 0.2, 0.2))
    assert c.start == pytest.approx(5.0 / 11, abs=1e-3) and c.end == pytest.approx(5.0 / 11 + lr.CUE_HOLD, abs=1e-3)
    assert lr.parse_cues({"cues": [{"cue": "circle", "box_2d": [1, 2, 3], "label": None}]}, beat, 0, 5, 4) == []


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_renders_a_checked_1080x1920_animatic(tmp_path):
    from app.config import load_settings

    settings = load_settings({"DATABASE_URL": "postgresql://x@y/z", "STORAGE_BACKEND": "local"})
    sb = _sb()
    panels = {}
    for i, p in enumerate(sb.panels):
        path = tmp_path / f"{p.panel_id}.png"
        path.write_bytes(solid_png(rgb=(40 * i, 90, 140)))
        panels[p.panel_id] = path
    audio = []
    for b in sb.beats:
        wav = tmp_path / f"{b.beat_id}.wav"
        wav.write_bytes(pcm_to_wav(b"\x00\x00" * 24000))
        audio.append(lr.BeatAudio(b.beat_id, wav, 1.0, "Peter dodges the punch and looks surprised.", b.beat_id, "x"))
    cues = [lr.Cue("B01", "arrow", (0.4, 0.4, 0.2, 0.1), 0.2, 2.0, "Rivalry"),
            lr.Cue("B04", "circle", (0.4, 0.6, 0.2, 0.1), 15.0, 17.0),
            lr.Cue("B03", "outline", (0.2, 0.2, 0.3, 0.1), 9.0, 10.0),
            lr.Cue("B03", "underline", (0.2, 0.5, 0.3, 0.05), 10.0, 11.0)]
    media, vtt, checks, tl = lr.render_animatic(settings, sb, panels, audio, cues, tmp_path)
    assert checks.passed, checks.errors
    assert (checks.width, checks.height) == (1080, 1920) and checks.has_audio
    assert checks.duration_seconds == pytest.approx(tl.total, abs=0.1)
    assert vtt.read_text().startswith("WEBVTT") and "Peter dodges" in vtt.read_text()


def test_overlays_resolve_from_the_app_root_not_the_installed_package():
    from app.config import REPO_ROOT

    assert lr.OVERLAYS == REPO_ROOT / "assets" / "overlays"
    assert (lr.OVERLAYS / "ring.png").exists() and (lr.OVERLAYS / "arrow.png").exists()


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_parallax_layers_render(tmp_path):
    from app.config import load_settings

    settings = load_settings({"DATABASE_URL": "postgresql://x@y/z", "STORAGE_BACKEND": "local"})
    sb = _sb()
    panels, depths, audio = {}, {}, []
    for i, p in enumerate(sb.panels):
        path = tmp_path / f"{p.panel_id}.png"
        path.write_bytes(solid_png(rgb=(40 * i, 90, 140)))
        panels[p.panel_id] = path
        d = tmp_path / f"{p.panel_id}-depth.png"
        d.write_bytes(solid_png(rgb=(30 + 40 * i,) * 3))   # flat maps of different depths
        depths[p.panel_id] = d
    for b in sb.beats:
        wav = tmp_path / f"{b.beat_id}.wav"
        wav.write_bytes(pcm_to_wav(b"\x00\x00" * 24000))
        audio.append(lr.BeatAudio(b.beat_id, wav, 1.0, "Peter dodges.", b.beat_id, "x"))
    media, vtt, checks, tl = lr.render_animatic(settings, sb, panels, audio, [], tmp_path, name="px",
                                                depths={k: v for k, v in depths.items() if k in ("P1", "P4")})
    assert checks.passed, checks.errors
    assert (tmp_path / "layer_P1_fg.png").exists() and not (tmp_path / "layer_P2_fg.png").exists()


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_animated_clip_segment_fills_a_longer_panel(tmp_path):
    import subprocess

    from app.config import load_settings

    settings = load_settings({"DATABASE_URL": "postgresql://x@y/z", "STORAGE_BACKEND": "local"})
    clip = tmp_path / "clip.mp4"   # a 2-second 720x1280 24 fps clip, like Veo's
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=720x1280:rate=24:duration=2",
                    "-pix_fmt", "yuv420p", str(clip)], check=True)
    out = lr.render_segment(settings, clip, "screen_setup", 3.0, tmp_path / "seg.mp4", clip=clip)
    assert lr.media_seconds(settings, out) == pytest.approx(3.0, abs=0.1)
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries",
                            "stream=width,height", "-of", "csv=p=0", str(out)], capture_output=True, text=True)
    assert probe.stdout.strip() == "1080,1920"
