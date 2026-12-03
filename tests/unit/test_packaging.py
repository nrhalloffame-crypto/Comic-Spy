"""Packaging cards (titles, opening and reveal frames): inactive until approved, then pinned and checked."""
import pytest
import yaml

from app.workers import packaging


@pytest.fixture
def approved(monkeypatch):
    data = {**yaml.safe_load(packaging.CARDS.read_text()), "status": "approved"}
    monkeypatch.setattr(packaging, "_data", lambda: data)


@pytest.fixture
def proposed(monkeypatch):
    data = {**yaml.safe_load(packaging.CARDS.read_text()), "status": "proposed"}
    monkeypatch.setattr(packaging, "_data", lambda: data)


def test_cards_file_is_complete_and_approved():
    data = yaml.safe_load(packaging.CARDS.read_text())
    assert data["status"] == "approved" and data["max_title_chars"] == 55     # editor, 2026-11-24
    ids = [c["id"] for c in data["cards"]]
    assert ids == [f"PK-{i:02d}" for i in range(1, 14)]
    assert [c["id"] for c in packaging.cards()] == ids  # PK-08..12 approved 2026-12-02, PK-13 2026-12-03 (owner)
    for c in data["cards"]:
        assert all(c[k] for k in ("title", "principle", "agent2", "agent4", "done_wrong", "sources"))


def test_nothing_changes_while_proposed(proposed):
    assert not packaging.approved()
    assert packaging.script_text() == "" and packaging.review_check() == {}
    assert packaging.title_problems(["x" * 90, "#Shorts"], "Flash Thompson") == []


def test_approved_cards_are_pinned_and_checked(approved):
    text = packaging.script_text()
    assert text.startswith("PACKAGING") and "[PK-01] Name the character first" in text and "[PK-07]" in text
    assert list(packaging.review_check()) == ["packaging_delivered"]
    good = ["Was Flash Thompson in Spider-Man's first comic?", "Flash has bullied Peter since 1962"]
    assert packaging.title_problems(good, "Flash Thompson") == []
    long = ["Flash Thompson " + "and the long story of a rivalry that goes way back", "Peter's bully, #Shorts"]
    problems = packaging.title_problems(long, "Flash Thompson")
    assert any("title 1 is 65 characters" in p for p in problems) and any("hashtag" in p for p in problems)
    nameless = ["A rivalry older than you think", "This bully goes back to 1962"]
    assert any("names Flash Thompson" in p for p in packaging.title_problems(nameless, "Flash Thompson"))
    assert packaging.title_problems(["Spider-Man's oldest rival", "x"], "Spider-Man (Peter Parker)") == []


def test_agent4_rubric_gains_the_packaging_check(approved):
    from app.workers.review import parse_review, rubric_for

    rubric = rubric_for(None)
    assert "packaging_delivered" in rubric and "rules_followed" not in rubric
    _, defects, _ = parse_review({"checks": {k: True for k in rubric} | {"packaging_delivered": False}}, rubric)
    assert defects[0]["owner"] == "script" and "packaging_delivered" in defects[0]["defect"]


def test_release_title_is_the_editors_pick():
    from app.control.approvals import ApprovalError, release_title

    options = ["Was Flash Thompson in Spider-Man's first comic?", "Flash has bullied Peter since 1962"]
    assert release_title(None, options) == options[0]
    assert release_title("  Flash has bullied   Peter since 1962 ", options) == options[1]
    for bad, msg in (("   ", "empty"), ("x" * 101, "100"), ("a <b>", "< or >")):
        with pytest.raises(ApprovalError, match=msg):
            release_title(bad, options)


def _with_cards(monkeypatch, on: set[str]):
    data = yaml.safe_load(packaging.CARDS.read_text())
    data["status"] = "approved"
    for c in data["cards"]:
        if c["id"] in on:
            c["status"] = "approved"
    monkeypatch.setattr(packaging, "_data", lambda: data)


def test_proposed_cards_stay_out_until_approved(monkeypatch):
    data = yaml.safe_load(packaging.CARDS.read_text())
    data["status"] = "approved"
    for c in data["cards"]:
        if c["id"] >= "PK-08":
            c["status"] = "proposed"
    monkeypatch.setattr(packaging, "_data", lambda: data)
    ids = [c["id"] for c in packaging.cards()]
    assert "PK-07" in ids and "PK-08" not in ids
    assert "PK-10" not in packaging.script_text()
    assert packaging.title_problems(["Flash's INSANE SECRET FIGHT"], "Flash Thompson") == []


def test_hype_words_and_caps_once_approved(monkeypatch):
    _with_cards(monkeypatch, {"PK-10"})
    out = packaging.title_problems(["Flash's INSANE SECRET FIGHT", "Flash picked on Peter"], "Flash Thompson")
    assert any("hype words" in p for p in out) and any("ALL-CAPS" in p for p in out)


def test_title_shape_rotation(monkeypatch):
    _with_cards(monkeypatch, {"PK-09"})
    recent = ["Why did Flash pick on Peter", "Why does Peter wear glasses", "Flash has bullied Peter since 1962"]
    assert packaging.opening("Why did Flash fall?") == "why did"
    out = packaging.title_problems(["Why did the crowd cheer?", "Flash lost in front of everyone"], "Flash Thompson",
                                   recent)
    assert any("title 1 opens 'why did" in p for p in out) and not any("title 2" in p for p in out)
    assert packaging.title_problems(["Why did Flash's crowd cheer?"], "Flash", recent[:2]) == []  # too few to judge
