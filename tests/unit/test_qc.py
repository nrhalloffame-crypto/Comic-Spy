"""Final-cut QC (app/control/qc.py): parsing and comparisons, no ffmpeg or network needed."""
from app.control.qc import length_checks, parse_loudness, word_match


def test_loudness_summary_is_read():
    err = "... I: -30.0 LUFS ...\nSummary:\n\n  Integrated loudness:\n    I:         -14.6 LUFS\n" \
          "  True peak:\n    Peak:       -1.8 dBFS\n"
    assert parse_loudness(err) == (-14.6, -1.8)


def test_dropped_frames_and_short_audio_are_caught():
    info = {"streams": [
        {"codec_type": "video", "width": 1080, "height": 1920, "r_frame_rate": "30/1", "duration": "10.000",
         "nb_read_frames": "297"},
        {"codec_type": "audio", "duration": "9.700"}]}
    checks = {c.name: c for c in length_checks(info)}
    assert checks["format"].ok
    assert not checks["frames"].ok and not checks["audio length"].ok


def test_narration_words_survive_or_go_missing():
    script = "Flash takes a swing, and Peter slips right past it."
    assert word_match(script, "flash takes a swing and peter slips right past it")[0] == 1.0
    score, missing = word_match(script, "flash takes a swing and [music] past it")
    assert score < 0.92 and "peter" in missing
