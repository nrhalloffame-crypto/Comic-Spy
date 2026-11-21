"""Agent 2 without network: the draft-to-storyboard build and its checks."""
import copy

import pytest

from app.adapters.deep_research import SearchRun, WebSource
from app.config import REPO_ROOT
from app.workers.research import Lead, build_live_brief, merge_confirmations
from app.workers.script import (DRAFT_SCHEMA, build_storyboard, playbook_guidance, playbook_section,
                                verified_claims)

LEAD = Lead("CS-001", 1, "Peter Parker", "Marvel", "topic", "moment", "Amazing Fantasy #15, x",
            "Spider-Man (2002)", "Peter vs. Flash", "https://www.youtube.com/watch?v=jM7Eou4bV-Q")
SRC = [WebSource("S1", "q", "https://www.comics.org/issue/17099/", "GCD", "",
                 "Peter Parker is bitten by a radioactive spider and gains the abilities of a spider."),
       WebSource("S2", "q", "https://www.wikidata.org/wiki/Q1", "WD", "", "characters: Spider-Man, Flash Thompson")]
EP = {"code": "CS-001", "number": 1, "playlist": "Marvel · Peter Parker", "topic": "t", "film": "Spider-Man (2002)"}


def verified_brief():
    draft = {"claims": [{
        "statement": "AF15 gives Peter spider powers and introduces Flash.", "kind": "observation",
        "screen": {"release_or_cut": "x", "scene_locator": "hallway"},
        "comic": {"title": "Amazing Fantasy", "issue": "15", "continuity": "Earth-616", "scene_locator": "origin"},
        "screen_shows": "s", "comic_shows": "Peter gains spider powers; Flash debuts.",
        "findings": [{"source_id": "S1", "excerpt": "bitten by a radioactive spider", "source_type": "database",
                      "relation": "supports"},
                     {"source_id": "S2", "excerpt": "characters: Spider-Man, Flash Thompson",
                      "source_type": "database", "relation": "supports"}],
        "gap": "g"}],
        "supported_comparison": "c", "observations": [], "interpretations": [], "lesson_note": "l"}
    brief, _ = build_live_brief(LEAD, draft, SearchRun(sources=SRC))
    conf = {"claim_key": "CS-001-C01", "decision": "confirmed", "screen_release": "Movieclips upload",
            "screen_start": "1:11", "screen_end": "1:14", "screen_shows": "Peter dodges Flash, surprised",
            "comic_page": None, "comic_panel": None, "comic_shows": None, "note": None, "confirmed_by": "heka",
            "comic_basis": "sources"}
    return merge_confirmations(brief, [conf], LEAD)


def good_draft():
    c = ["CS-001-C01"]

    def panel(line=None, pose="none", claims=(), labels=()):
        return {"kristen_line": line, "kristen_pose": pose, "claim_ids": list(claims), "source_labels": list(labels),
                "illustration_direction": "original art", "framing": "9:16", "hold_seconds": 2,
                "captions": [], "transition": "cut"}

    def beat(panel_id, start, end, vo, claims=()):
        return {"panel": panel_id, "start": start, "end": end, "voiceover": vo, "claim_ids": list(claims),
                "evidence_locator": None, "graphic_instructions": "illustration", "layout": "full frame",
                "captions": [], "transition": None}

    return {
        "format_id": "F02", "format_reason": "one question", "target_duration": 25,
        "hook": "Why does Peter look so surprised?", "payoff": "Because it was all new.",
        "title_options": ["Peter's Surprise Dodge", "Flash Debuted With Peter"],
        "panels": [panel("Why does Peter look so surprised?", "walking_toward_camera"),
                   panel(claims=c, labels=["Screen · Spider-Man (2002)"]),
                   panel(claims=c, labels=["Comic · Amazing Fantasy #15"]),
                   panel(claims=c),
                   panel("Every power was brand new.", "resting_crossed_paws")],
        "beats": [beat("P1", 0, 3, "Why does Peter look so surprised?"),
                  beat("P2", 3, 9, "Flash swings, and Peter slips the punch, wide-eyed.", c),
                  beat("P3", 9, 15, "In the 1962 comic, the bite gives him a spider's abilities.", c),
                  beat("P4", 15, 21, "And Flash Thompson debuts in that very same issue.", c),
                  beat("P5", 21, 25, "So the surprise fits: it was all brand new.")],
        "evidence": [{"claim_id": "CS-001-C01", "script_line": "Flash Thompson debuts in that very same issue.",
                      "kind": "observation"}],
        "references_used": [{"reference_id": "CS-REF-03-M01", "technique": "freeze and arrow", "beat_number": 2}],
        "lesson_note": "none",
    }


def build(draft, refs=("CS-REF-03-M01",)):
    brief = verified_brief()
    return build_storyboard(draft, ep=EP, brief=brief, brief_revision_id=4, revision=1, playbook_version="1.11",
                            verified={c["claim_id"] for c in verified_claims(brief)}, approved_refs=set(refs))


def test_good_draft_becomes_a_ready_storyboard():
    sb, problems = build(good_draft())
    assert problems == [] and sb.status.value == "ready_for_production"
    assert [p.panel_id for p in sb.panels] == ["P1", "P2", "P3", "P4", "P5"]
    assert sb.panels[1].reconstruction_label == "Illustrated reconstruction"
    assert sb.comic_issue == "Amazing Fantasy #15" and "Movieclips upload" in sb.screen_release
    assert sb.references_used[0].beat_id == "B02" and sb.evidence[0].source_ref == "brief:4#CS-001-C01"
    assert sb.editorial.narration.startswith("Why does Peter")


@pytest.mark.parametrize("mutate,expected", [
    (lambda d: d["beats"][1]["claim_ids"].append("CS-001-C09"), "not verified claims"),
    (lambda d: d["beats"][2].update(voiceover='The caption says "with great power there must also come great '
                                              'responsibility, always" here.'), "paraphrase instead"),
    (lambda d: d["beats"][2].update(voiceover="word " * 60), "words per second"),
    (lambda d: d["references_used"][0].update(reference_id="CS-REF-04-M06"), "not an approved"),
    (lambda d: d["panels"][2].update(source_labels=["Film"]), "'Comic · …' source label"),
    (lambda d: d["panels"][0].update(kristen_pose="none"), "approved pose"),
    (lambda d: d.update(target_duration=45), "outside F02"),
    (lambda d: d["panels"].pop(), "exactly 5 panels"),
    (lambda d: d.update(evidence=[]), "without an evidence line"),
])
def test_bad_drafts_are_caught_with_a_reason(mutate, expected):
    d = copy.deepcopy(good_draft())
    mutate(d)
    sb, problems = build(d)
    assert sb is None and any(expected in p for p in problems), problems


def test_overlapping_beats_fail_the_contract():
    d = copy.deepcopy(good_draft())
    d["beats"][2]["start"] = 8
    sb, problems = build(d)
    assert sb is None and any("overlaps" in p for p in problems)


def test_unverified_claims_are_not_offered_to_the_writer():
    brief = verified_brief()
    assert [c["claim_id"] for c in verified_claims(brief)] == ["CS-001-C01"]
    assert verified_claims(brief)[0]["screen"]["timestamp"] == "1:11–1:14"


def test_playbook_sections_for_agent_2():
    text = (REPO_ROOT / "FORMAT_PLAYBOOK.md").read_text()
    assert "Kristen’s question" in playbook_section(text, "Round 1 five-panel template")
    g = playbook_guidance(text)
    assert "## Agent 2 handoff" in g and "F05 · Same Movie" in g and "## 3. Video Production" not in g


def test_draft_schema_fits_structured_outputs():
    from app.adapters.models import strict_schema
    s = strict_schema(DRAFT_SCHEMA)
    assert s["additionalProperties"] is False
    assert "none" in s["properties"]["panels"]["items"]["properties"]["kristen_pose"]["enum"]


def test_revision_prompt_puts_editor_notes_first_with_the_previous_version():
    from app.workers.script import storyboard_summary, user_prompt
    sb, _ = build(good_draft())
    prompt = user_prompt(EP, [], [], [], "playbook", revising=(sb, [{"note": "Make Flash's debut the reveal.",
                                                                    "by": "heka"}]))
    assert "THIS IS A REVISION of storyboard revision 1" in prompt
    assert "- (heka) Make Flash's debut the reveal." in prompt
    assert storyboard_summary(sb).splitlines()[0].startswith("Format F02, 25s")
    assert "B04 P4 15-21s: And Flash Thompson debuts" in prompt
