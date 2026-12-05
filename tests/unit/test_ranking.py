import re
"""Ranking Shorts (app/control/ranking.py): spec checks and timing, no network."""
from pathlib import Path

import pytest

from app.control.ranking import MIN_ENTRY, RankingError, load_spec, plan

SPEC = Path(__file__).resolve().parents[2] / "assets" / "ranking" / "RK-001.yaml"


def test_pilot_spec_loads_with_a_full_leaderboard():
    spec = load_spec(SPEC)
    assert sorted(e["rank"] for e in spec["entries"]) == list(range(1, 6))
    assert spec["entries"][-1]["rank"] == 1          # #1 is revealed last
    for e in spec["entries"]:
        assert (SPEC.parents[1] / "poses" / spec["code"] / f"{e['id']}.yaml").is_file()


def test_timing_follows_the_voice():
    spec = load_spec(SPEC)
    seconds = {"intro": 2.0, **{e["id"]: 3.5 for e in spec["entries"]}}
    p = plan(spec, seconds)
    first, second = p["entries"][0], p["entries"][1]
    assert first["voice_at"] > 2.0 and first["duration"] > 5.5     # the intro plays over the first entry
    assert second["start"] == pytest.approx(first["duration"]) and second["duration"] >= MIN_ENTRY
    assert p["duration"] == pytest.approx(sum(e["duration"] for e in p["entries"]))
    short = plan(spec, {"intro": 1.0, **{e["id"]: 1.0 for e in spec["entries"]}})
    assert all(e["duration"] >= MIN_ENTRY for e in short["entries"])


def test_duplicate_ranks_are_refused(tmp_path):
    bad = tmp_path / "x.yaml"
    bad.write_text("code: RK-999\ntitle: T\nintro: I\nslots: 3\nentries:\n"
                   "  - {id: E1, rank: 1, label: a, emoji: x, line: l}\n  - {id: E2, rank: 1, label: b, emoji: x, line: l}\n")
    with pytest.raises(RankingError, match="unique"):
        load_spec(bad)


def test_voice_speed_plays_lines_faster_with_the_same_pitch():
    import io, math, struct, wave
    from app.adapters.vertex import wav_seconds
    from app.control.voice import VOICE_SPEED, speed_up

    rate, secs = 24000, 2.0
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * i / rate)))
                               for i in range(int(rate * secs))))
    wav = buf.getvalue()
    assert VOICE_SPEED == 1.25
    assert abs(wav_seconds(speed_up(wav)) - secs / 1.25) < 0.05
    assert speed_up(wav, 1.0) == wav


def test_every_entry_needs_a_source_with_its_year(tmp_path):
    import pytest, yaml
    from app.control.ranking import RankingError
    spec = yaml.safe_load(SPEC.read_text(encoding="utf-8"))
    for e in spec["entries"]:
        assert re.search(r"(19|20)\d{2}", e["source"])
    spec["entries"][0]["source"] = "The Amazing Spider-Man #25"   # no year
    bad = tmp_path / "bad.yaml"
    bad.write_text(yaml.safe_dump(spec), encoding="utf-8")
    with pytest.raises(RankingError, match="source with its year"):
        load_spec(bad)
    spec["entries"][0]["source"] = "Spider-Man (2002)"
    spec["entries"][0]["source_kind"] = "movie"
    bad.write_text(yaml.safe_dump(spec), encoding="utf-8")
    assert load_spec(bad)["entries"][0]["source_kind"] == "movie"


def test_guide_countdown_has_a_hook_a_splash_and_a_close():
    from app.control.ranking import CLOSE_HOLD, HOOK_MIN, SPLASH_HOLD
    spec = load_spec(SPEC.parent / "CS-005.yaml")
    assert [e["rank"] for e in spec["entries"]] == [5, 4, 3, 2, 1] and spec["criterion"]
    p = plan(spec, {"intro": 3.3, "close": 2.4, **{e["id"]: 4.0 for e in spec["entries"]}})
    assert p["hook"]["duration"] >= HOOK_MIN and p["entries"][0]["start"] == p["hook"]["duration"]
    assert all(e["voice_at"] == 0 for e in p["entries"])                      # the intro plays in the hook
    one = p["entries"][-1]
    assert one["rank"] == 1 and one["duration"] == pytest.approx(p["entries"][0]["duration"] + SPLASH_HOLD)
    assert p["close"]["start"] == pytest.approx(one["start"] + one["duration"])
    assert p["duration"] == pytest.approx(p["close"]["start"] + 2.4 + CLOSE_HOLD)


def test_guide_countdown_must_run_five_to_one(tmp_path):
    import yaml
    spec = yaml.safe_load((SPEC.parent / "CS-005.yaml").read_text(encoding="utf-8"))
    spec["entries"][0], spec["entries"][1] = spec["entries"][1], spec["entries"][0]
    bad = tmp_path / "bad.yaml"
    bad.write_text(yaml.safe_dump(spec, allow_unicode=True), encoding="utf-8")
    with pytest.raises(Exception, match="count down"):
        load_spec(bad)


def test_fast_format_opens_on_number_one_and_stays_short():
    from app.control.ranking import FAST_ONE_EXTRA, FAST_TAIL
    spec = load_spec(SPEC.parent / "CS-006.yaml")
    assert spec["format"] == "fast" and spec["intro"] == spec["tease"]["line"]
    assert len(spec["tease"]["line"].split()) <= 10
    p = plan(spec, {"intro": 2.0, **{e["id"]: 2.6 for e in spec["entries"]}})
    assert p["fast"] and p["tease"]["id"] == "E5" and p["tease"]["start"] == 0
    assert p["entries"][0]["start"] == p["tease"]["duration"] and [e["rank"] for e in p["entries"]] == [5, 4, 3, 2, 1]
    assert p["entries"][-1]["duration"] == pytest.approx(2.6 + FAST_TAIL + FAST_ONE_EXTRA)
    assert "close" not in p and p["duration"] < 25


def test_fast_format_rejects_long_lines(tmp_path):
    import yaml
    spec = yaml.safe_load((SPEC.parent / "CS-006.yaml").read_text(encoding="utf-8"))
    spec["tease"]["line"] = "This is a very long opening line that nobody will ever wait for"
    bad = tmp_path / "bad.yaml"
    bad.write_text(yaml.safe_dump(spec, allow_unicode=True), encoding="utf-8")
    with pytest.raises(Exception, match="10 words"):
        load_spec(bad)


def test_tight_pace_hides_number_one_and_runs_short():
    from app.control.ranking import TIGHT
    spec = load_spec(SPEC.parent / "CS-008.yaml")
    assert spec["pace"] == "tight" and len(spec["tease"]["line"].split()) <= TIGHT["tease_words"]
    p = plan(spec, {"intro": 1.6, **{e["id"]: 2.0 for e in spec["entries"]}})
    assert p["tease"]["hide"] and p["tease"]["prompt"] == "GUESS #1?"
    assert p["entries"][0]["duration"] == pytest.approx(TIGHT["entry_min"])
    assert p["entries"][-1]["duration"] == pytest.approx(max(TIGHT["entry_min"], 2.0 + TIGHT["tail"]) + TIGHT["one_extra"])
    assert p["duration"] < 18


def test_tight_pace_rejects_long_lines(tmp_path):
    import yaml
    spec = yaml.safe_load((SPEC.parent / "CS-008.yaml").read_text(encoding="utf-8"))
    spec["entries"][0]["line"] = "Five. This line is far too long for the tight pace."
    bad = tmp_path / "bad.yaml"
    bad.write_text(yaml.safe_dump(spec, allow_unicode=True), encoding="utf-8")
    with pytest.raises(Exception, match="allows 8"):
        load_spec(bad)
