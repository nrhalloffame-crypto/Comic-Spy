"""Seed fixtures: mock provider responses are labeled and the mocked brief obeys the contract."""
import json
from pathlib import Path

from app.contracts.handoffs import ResearchBrief

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def test_every_mock_is_labeled_fixture():
    mocks = sorted((FIXTURES / "providers").glob("*.json"))
    assert len(mocks) == 5
    for m in mocks:
        assert "FIXTURE" in json.loads(m.read_text())["_fixture"], m.name


def test_mocked_claude_brief_validates():
    body = json.loads((FIXTURES / "providers" / "anthropic_messages_research.json").read_text())
    brief = ResearchBrief.model_validate(body["response"]["content"][0]["input"])
    assert brief.status == "needs_research" and brief.claims[0].gap


def test_test_narration_is_present_and_small():
    wav = FIXTURES / "narration" / "fixture_test_narration.wav"
    assert wav.read_bytes()[:4] == b"RIFF" and wav.stat().st_size < 200_000
