from app.workers.review import RUBRIC, build_prompt, parse_review


def _sb():
    from app.workers.fixtures import storyboard
    return storyboard("CS-001", 1, "Spider-Man", 1, "v1.11")


def test_prompt_carries_storyboard_claims_and_rubric():
    sb = _sb()
    prompt = build_prompt(sb, [{"claim_id": "CS-001-C01", "kind": "observation", "statement": "Flash punches"}],
                          {"B01": [0.0, 4.2]})
    assert "B01 P1 0.0-4.2s" in prompt and "CS-001-C01 (observation): Flash punches" in prompt
    assert all(k in prompt for k in RUBRIC)


def test_all_checks_true_and_no_defects_passes():
    checks, defects, lesson = parse_review({"checks": {k: True for k in RUBRIC}, "defects": [],
                                            "lesson_note": "Keep the reveal circle."})
    assert all(checks.values()) and defects == [] and lesson == "Keep the reveal circle."


def test_failed_or_missing_checks_become_defects():
    data = {"checks": {**{k: True for k in RUBRIC}, "cues_on_target": False}, "defects": [
        {"beat_id": "B04", "start_seconds": 18.2, "defect": "the circle misses Flash", "owner": "production",
         "required_change": "move the circle onto Flash"},
        {"beat_id": "nonsense", "defect": "", "owner": "x"}]}
    del data["checks"]["pacing_ok"]
    checks, defects, _ = parse_review(data)
    assert checks["cues_on_target"] is False and checks["pacing_ok"] is False
    assert defects[0] == {"beat_id": "B04", "start": 18.2, "defect": "the circle misses Flash",
                          "owner": "production", "required_change": "move the circle onto Flash"}
    assert any("pacing_ok" in d["defect"] for d in defects)     # unanswered check is a defect
    assert len(defects) == 3                                    # empty one dropped; failed checks added
