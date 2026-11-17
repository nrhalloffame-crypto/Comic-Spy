"""Shared fixtures. All episode content here is synthetic test data, not verified research."""
from __future__ import annotations

import copy
import shutil
from pathlib import Path

import pytest

from app.config import load_settings

FIXTURES = Path(__file__).parent / "fixtures"

SYNTHETIC_SCREEN = {"film": "Spider-Man (2002)", "release_or_cut": "FIXTURE theatrical cut",
                    "source_url": "https://www.youtube.com/watch?v=jM7Eou4bV-Q", "timestamp_start": "0:10"}
SYNTHETIC_COMIC = {"title": "Amazing Fantasy", "issue": "#15", "continuity": "Earth-616",
                   "page": "FIXTURE p.0", "panel": "0"}


@pytest.fixture
def settings(tmp_path):
    return load_settings({"DATABASE_URL": "postgresql://localhost/test", "STORAGE_BACKEND": "local",
                          "LOCAL_STORAGE_ROOT": str(tmp_path / "store"), "APP_ENV": "test"})


@pytest.fixture
def needs_ffmpeg():
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        pytest.skip("ffmpeg/ffprobe not installed")


def _panel(pid, purpose, **extra):
    base = {"panel_id": pid, "purpose": purpose, "illustration_direction": "FIXTURE direction",
            "framing": "9:16 centered", "hold_seconds": 1.0, "transition": "cut"}
    base.update(extra)
    return base


def _beat(bid, pid, start, end, **extra):
    base = {"beat_id": bid, "panel_id": pid, "short": {"start": start, "end": end},
            "voiceover": "FIXTURE line", "graphic_instructions": "FIXTURE original graphic", "layout": "full frame"}
    base.update(extra)
    return base


@pytest.fixture
def storyboard_data():
    """A minimal valid storyboard/1 record for Short 001 (synthetic)."""
    claim = "CS-001-C01"
    data = {
        "episode_code": "CS-001", "slate_number": 1, "revision": 1, "playlist": "Marvel · Peter Parker",
        "screen_release": "FIXTURE theatrical cut", "comic_issue": "Amazing Fantasy #15",
        "comic_continuity": "Earth-616", "format_id": "F02", "playbook_version": "1.11",
        "target_duration": 25, "brief_revision_id": 1,
        "panels": [
            _panel("P1", "question", kristen_line="FIXTURE question?", kristen_pose="walking_toward_camera"),
            _panel("P2", "screen_setup", source_labels=["Screen · Spider-Man (2002)"], claim_ids=[claim],
                   reconstruction_label="Illustrated reconstruction"),
            _panel("P3", "comic_evidence", source_labels=["Comic · Amazing Fantasy #15"], claim_ids=[claim],
                   reconstruction_label="Illustrated reconstruction"),
            _panel("P4", "comparison_reveal", claim_ids=[claim], hold_seconds=3),
            _panel("P5", "character_payoff", kristen_line="FIXTURE payoff.", kristen_pose="resting_crossed_paws"),
        ],
        "beats": [
            _beat("B01", "P1", 0, 3),
            _beat("B02", "P2", 3, 9, claim_ids=[claim]),
            _beat("B03", "P3", 9, 15, claim_ids=[claim]),
            _beat("B04", "P4", 15, 21, claim_ids=[claim]),
            _beat("B05", "P5", 21, 25),
        ],
        "editorial": {"hook": "FIXTURE hook", "narration": "FIXTURE narration", "payoff": "FIXTURE payoff",
                      "title_options": ["FIXTURE title A", "FIXTURE title B"]},
        "evidence": [{"claim_id": claim, "script_line": "FIXTURE line", "kind": "observation",
                      "source_ref": "brief:1#CS-001-C01"}],
        "status": "ready_for_production",
    }
    return copy.deepcopy(data)
