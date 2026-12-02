"""Director's study (app/control/director.py), with a fake Gemini."""
import json

import pytest

from app.control.director import study, video_id


def test_video_ids():
    assert video_id("https://www.youtube.com/shorts/OiK7zYakjQQ") == "OiK7zYakjQQ"
    assert video_id("https://youtu.be/h-bs8ZtbPX0") == "h-bs8ZtbPX0"
    with pytest.raises(ValueError):
        video_id("https://example.com/x")


class _Res:
    def __init__(self):
        self.data, self.cost_usd, self.model = {"premise": "p", "shots": []}, 0.05, "m"


class _Gemini:
    def __init__(self, fail=()):
        self.calls, self.fail = [], set(fail)

    def json_from_video(self, model, url, prompt, *, max_tokens, fps):
        self.calls.append((url, fps))
        if video_id(url) in self.fail:
            raise RuntimeError("blocked")
        return _Res()


def test_study_saves_skips_and_survives_a_failure(tmp_path):
    g = _Gemini(fail={"bbbbbbb"})
    urls = ["https://www.youtube.com/shorts/aaaaaaa", "https://www.youtube.com/shorts/bbbbbbb"]
    out = study(g, "m", urls, tmp_path, fps=4)
    assert [r["status"][:7] for r in out] == ["studied", "failed:"]
    assert g.calls[0][1] == 4
    assert json.loads((tmp_path / "aaaaaaa.json").read_text())["breakdown"]["premise"] == "p"
    again = study(g, "m", urls[:1], tmp_path)
    assert again[0]["status"] == "already studied" and len(g.calls) == 2
