import pytest

from app.storyboard_edits import EditError, apply_edits


def _sb():
    from app.workers.fixtures import storyboard
    return storyboard("CS-001", 1, "Spider-Man", 1, "v1.11").model_dump(mode="json")


def test_replaces_everywhere_but_art_directions_and_ids():
    sb = _sb()
    line = sb["beats"][3]["voiceover"]
    word = line.split()[0]
    sb["panels"][3]["illustration_direction"] = f"{word} in the art direction"
    out, counts = apply_edits(sb, [{"find": word, "replace": "ZZZ"}])
    assert out["beats"][3]["voiceover"].startswith("ZZZ") and counts[0] >= 1
    assert out["panels"][3]["illustration_direction"] == f"{word} in the art direction"
    assert sb["beats"][3]["voiceover"] == line          # the original is untouched
    assert [b["beat_id"] for b in out["beats"]] == [b["beat_id"] for b in sb["beats"]]


def test_every_edit_must_match():
    with pytest.raises(EditError, match="not found"):
        apply_edits(_sb(), [{"find": "no such words anywhere", "replace": "x"}])
    with pytest.raises(EditError, match="needs text"):
        apply_edits(_sb(), [{"find": "  ", "replace": "x"}])
