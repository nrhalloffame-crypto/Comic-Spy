"""Consistency check for stop-motion poses (app/control/consistency.py), on small synthetic frames."""
from PIL import Image, ImageDraw

from app.control.consistency import score


def _frame(path, x, extra=None):
    im = Image.new("RGB", (270, 480), (200, 205, 190))          # hallway wall
    d = ImageDraw.Draw(im)
    d.rectangle((0, 330, 270, 480), fill=(150, 160, 170))      # floor
    d.rectangle((x, 200, x + 40, 380), fill=(40, 70, 160))      # a character in a blue jacket, moving right
    if extra:
        extra(d)
    im.save(path)


def _seq(tmp_path, n=9, odd=None):
    frames = []
    for i in range(n):
        f = f"f{i}.png"
        _frame(tmp_path / f, 40 + i * 12, odd if i == 4 else None)
        frames.append({"file": f, "at": i * 0.3})
    return frames


def test_smooth_motion_is_not_flagged(tmp_path):
    assert not [s.id for s in score(tmp_path, _seq(tmp_path)) if s.flagged]


def test_something_appearing_for_one_frame_is_flagged(tmp_path):
    frames = _seq(tmp_path, odd=lambda d: d.rectangle((150, 40, 260, 110), fill=(250, 20, 20)))
    flagged = [s for s in score(tmp_path, frames) if s.flagged]
    assert [s.id for s in flagged] == ["f4"]
    assert any("appeared" in r for r in flagged[0].reasons)


def test_background_jump_is_flagged(tmp_path):
    frames = _seq(tmp_path, odd=lambda d: d.rectangle((0, 330, 270, 480), fill=(110, 90, 60)))
    assert "f4" in [s.id for s in score(tmp_path, frames) if s.flagged]
