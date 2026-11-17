import pytest
from pydantic import ValidationError

from app.contracts.handoffs import (
    AffiliatePackage,
    Claim,
    EditorialDecision,
    ReplayEffect,
    ResearchBrief,
    Storyboard,
)
from app.contracts.jobs import JobResult
from tests.conftest import SYNTHETIC_COMIC, SYNTHETIC_SCREEN


# --- storyboard/1 -------------------------------------------------------------

def test_valid_storyboard(storyboard_data):
    sb = Storyboard.model_validate(storyboard_data)
    assert [p.panel_id for p in sb.panels] == ["P1", "P2", "P3", "P4", "P5"]


def test_panels_must_follow_template_order(storyboard_data):
    storyboard_data["panels"][2], storyboard_data["panels"][3] = storyboard_data["panels"][3], storyboard_data["panels"][2]
    with pytest.raises(ValidationError, match="panels must run"):
        Storyboard.model_validate(storyboard_data)


def test_runtime_must_fit_format_target(storyboard_data):
    storyboard_data["target_duration"] = 45  # F02 is 20-30s
    storyboard_data["beats"][-1]["short"]["end"] = 45
    with pytest.raises(ValidationError, match="F02 target"):
        Storyboard.model_validate(storyboard_data)


def test_f03_needs_five_claims(storyboard_data):
    storyboard_data["format_id"] = "F03"
    storyboard_data["target_duration"] = 40
    with pytest.raises(ValidationError, match="five separately verified claims"):
        Storyboard.model_validate(storyboard_data)


def test_claims_need_evidence_lines(storyboard_data):
    storyboard_data["beats"][1]["claim_ids"] = ["CS-001-C09"]
    with pytest.raises(ValidationError, match="without an evidence line"):
        Storyboard.model_validate(storyboard_data)


def test_overlapping_beats_rejected(storyboard_data):
    storyboard_data["beats"][1]["short"]["start"] = 2
    with pytest.raises(ValidationError, match="overlaps"):
        Storyboard.model_validate(storyboard_data)


def test_hold_status_requires_blocker(storyboard_data):
    storyboard_data["status"] = "needs_assets"
    with pytest.raises(ValidationError, match="must name the blocking"):
        Storyboard.model_validate(storyboard_data)
    storyboard_data.update(blocker="B03 comic panel art not cleared", blocker_owner="production")
    assert Storyboard.model_validate(storyboard_data).status.value == "needs_assets"


def test_references_must_point_at_known_beats(storyboard_data):
    storyboard_data["references_used"] = [{"reference_id": "CS-REF-02-M01", "technique": "cut to answer",
                                           "beat_id": "B09"}]
    with pytest.raises(ValidationError, match="unknown beat"):
        Storyboard.model_validate(storyboard_data)


def test_beat_needs_asset_or_graphic(storyboard_data):
    del storyboard_data["beats"][0]["graphic_instructions"]
    with pytest.raises(ValidationError, match="approved asset ID or original graphic"):
        Storyboard.model_validate(storyboard_data)


def test_replay_duration_follows_speed():
    base = {"asset_id": "A1", "source": {"start": 10, "end": 12}, "framing_target": "Peter's head",
            "bounds": {"x": 0.2, "y": 0.1, "w": 0.5, "h": 0.5, "space": "source"}}
    ReplayEffect.model_validate({**base, "speed": 0.5, "short": {"start": 5, "end": 9}})
    with pytest.raises(ValidationError, match="must take 4.00s"):
        ReplayEffect.model_validate({**base, "speed": 0.5, "short": {"start": 5, "end": 7}})


def test_unknown_fields_rejected(storyboard_data):
    storyboard_data["surprise"] = True
    with pytest.raises(ValidationError):
        Storyboard.model_validate(storyboard_data)


# --- research_brief/1 ---------------------------------------------------------

def _claim(**kw):
    data = {"claim_id": "CS-001-C01", "statement": "FIXTURE", "kind": "observation", "status": "verified",
            "screen": SYNTHETIC_SCREEN, "comic": SYNTHETIC_COMIC,
            "screen_shows": "FIXTURE", "comic_shows": "FIXTURE"}
    data.update(kw)
    return data


def test_verified_claim_needs_both_sources():
    with pytest.raises(ValidationError, match="both locators"):
        Claim.model_validate(_claim(comic=None))


def test_unresolved_claim_needs_gap():
    with pytest.raises(ValidationError, match="must state the gap"):
        Claim.model_validate(_claim(status="needs_research"))
    Claim.model_validate(_claim(status="needs_research", gap="comic page for the dodge not located"))


def test_screen_locator_must_be_reproducible():
    with pytest.raises(ValidationError, match="timestamp or a reproducible"):
        Claim.model_validate(_claim(screen={**SYNTHETIC_SCREEN, "timestamp_start": None}))


def test_brief_rules():
    brief = {"episode_code": "CS-001", "slate_number": 1, "character": "Peter Parker", "status": "verified",
             "claims": [_claim()]}
    with pytest.raises(ValidationError, match="comparison the sources support"):
        ResearchBrief.model_validate(brief)
    ResearchBrief.model_validate({**brief, "supported_comparison": "FIXTURE comparison"})
    with pytest.raises(ValidationError, match="prefixed with the episode code"):
        ResearchBrief.model_validate({**brief, "supported_comparison": "x",
                                      "claims": [_claim(claim_id="CS-002-C01")]})


# --- editorial/1 and affiliate/1 ------------------------------------------------

def test_editorial_revise_routes_to_owner():
    base = {"episode_code": "CS-001", "render_id": 1, "render_sha256": "a" * 64, "stage": "final"}
    with pytest.raises(ValidationError, match="defect, next owner"):
        EditorialDecision.model_validate({**base, "decision": "revise", "beat_id": "B04"})
    EditorialDecision.model_validate({**base, "decision": "revise", "beat_id": "B04", "defect": "reveal cropped",
                                      "next_owner": "production", "required_change": "widen crop"})
    with pytest.raises(ValidationError, match="release checks"):
        EditorialDecision.model_validate({**base, "decision": "pass"})


def test_affiliate_no_match_and_complete_package():
    AffiliatePackage.model_validate({"episode_code": "CS-001", "revision": 1, "placement": "none",
                                     "no_match_reason": "no direct match"})
    with pytest.raises(ValidationError, match="incomplete affiliate package"):
        AffiliatePackage.model_validate({"episode_code": "CS-001", "revision": 1, "placement": "shop_only",
                                         "asin": "B000000000"})


def test_job_result_blocked_needs_owner():
    with pytest.raises(ValidationError, match="name its owner"):
        JobResult.model_validate({"job_id": 1, "claim_token": "00000000-0000-0000-0000-000000000001",
                                  "outcome": "blocked"})
