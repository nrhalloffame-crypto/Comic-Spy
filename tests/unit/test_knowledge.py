"""Production knowledge without a database: passages, search maths, briefings and work-summary checks."""
import pytest

from app.config import REPO_ROOT
from app.knowledge.brief import Briefing
from app.knowledge.chunking import split_markdown, stages_for
from app.knowledge.embed import DIMS, HashEmbedder, VertexEmbedder
from app.knowledge.report import (
    INSTRUCTIONS,
    check_summary,
    code_summary,
    normalize,
    with_summary,
)
from app.knowledge.store import Hit, fuse, or_query

MD = """# Guide

## Agent 2 Script and Storyboard
Write fresh narration.

### Hand off the numbered storyboard
Number every beat.

## Integrate the Instructor Repository
Build notes, not rules.

## Agent 4 Editorial Quality and Rights
Check the reveal.

```
# not a heading
```
"""


def test_markdown_becomes_citable_passages_tagged_by_agent():
    ps = split_markdown(MD, "workflow")
    refs = [p.ref for p in ps]
    assert refs == ["workflow:agent-2-script-and-storyboard", "workflow:hand-off-the-numbered-storyboard",
                    "workflow:agent-4-editorial-quality-and-rights"]
    assert ps[1].heading == "Agent 2 Script and Storyboard › Hand off the numbered storyboard"
    assert ps[1].stages == ("script",)                         # inherits the Agent 2 section
    assert ps[2].stages == ("editorial_animatic", "editorial_final")
    assert "# not a heading" in ps[2].body                     # code fences aren't headings
    assert all("Build notes" not in p.body for p in ps)        # build notes are skipped


def test_the_real_playbook_and_workflow_split_cleanly():
    for path, prefix in ((REPO_ROOT / "FORMAT_PLAYBOOK.md", "playbook"),
                         (REPO_ROOT / "docs/plan/ai_production_workflow.md", "workflow")):
        ps = split_markdown(path.read_text(encoding="utf-8"), prefix)
        assert len(ps) > 15
        assert len({p.ref for p in ps}) == len(ps)             # every ref unique
        assert all(len(p.body) <= 1600 for p in ps)
    play = {p.ref: p for p in split_markdown((REPO_ROOT / "FORMAT_PLAYBOOK.md").read_text(), "playbook")}
    assert "playbook:choose-the-format" in play
    assert stages_for(["3. Video Production", "Shared render instructions"]) == ("animatic", "render", "images")


def test_long_sections_split_on_paragraphs_with_numbered_refs():
    body = "\n\n".join(f"Paragraph {i} " + "word " * 60 for i in range(12))
    ps = split_markdown(f"## Long one\n{body}\n", "doc")
    assert len(ps) > 1 and ps[0].ref == "doc:long-one" and ps[1].ref == "doc:long-one-2"
    assert all(len(p.body) <= 1600 for p in ps)


def test_fusion_rewards_passages_found_both_ways():
    scores = fuse(["a", "b", "c"], ["c", "d"])
    assert max(scores, key=scores.get) == "c"
    assert or_query("The caption covers Kristen's face!") == "the | caption | covers | kristen | face"
    assert or_query("a b") is None


def test_hash_embedder_puts_shared_words_closer():
    e = HashEmbedder()
    q = e.embed("caption covers the face", query=True)
    near = e.embed("captions cover Kristen's face in panel three", query=False)
    far = e.embed("upload privately and schedule the release", query=False)
    dot = lambda a, b: sum(x * y for x, y in zip(a, b))
    assert len(q) == DIMS and dot(q, near) > dot(q, far)


def test_vertex_embedder_request_shape_and_cost():
    sent = {}

    class Token:
        def get(self):
            return "tok"

    def transport(provider, url, payload, headers, timeout):
        sent.update(url=url, payload=payload, headers=headers)
        return {"predictions": [{"embeddings": {"values": [1.0] + [0.0] * (DIMS - 1),
                                                "statistics": {"token_count": 1000}}}]}

    e = VertexEmbedder(Token(), project="p", location="us-central1", model="gemini-embedding-001",
                       usd_per_mtok=0.15, transport=transport)
    v = e.embed("hello", query=True)
    assert sent["url"].endswith("/locations/us-central1/publishers/google/models/gemini-embedding-001:predict")
    assert sent["payload"]["instances"][0]["task_type"] == "RETRIEVAL_QUERY"
    assert sent["payload"]["parameters"]["outputDimensionality"] == DIMS
    assert sent["headers"]["authorization"] == "Bearer tok"
    assert v[0] == pytest.approx(1.0) and e.cost_usd == pytest.approx(0.00015)


GOOD = {"what_i_did": "Wrote the five-panel storyboard.", "key_decisions": ["F02, because one question"],
        "problems_and_fixes": [], "open_issues": ["P5 needs a calmer pose"], "lesson_proposed": "  ",
        "rules": [{"id": "L-0001", "status": "applied", "note": "captions kept under 24 characters"},
                  {"id": "playbook:choose-the-format", "status": "not_relevant", "note": "format was assigned"}]}
RULES = ["playbook:choose-the-format", "L-0001"]


def test_a_complete_summary_passes_and_is_stored_in_briefing_order():
    assert check_summary(GOOD, RULES) == []
    n = normalize(GOOD, RULES)
    assert [r["id"] for r in n["rules"]] == RULES and n["lesson_proposed"] is None
    assert n["problems_fixes"] == [] and n["open_issues"] == ["P5 needs a calmer pose"]


@pytest.mark.parametrize("change, expect", [
    ({"rules": GOOD["rules"][:1]}, "leaves out briefed rules: playbook:choose-the-format"),
    ({"rules": GOOD["rules"] + [{"id": "L-9999", "status": "applied", "note": "made up"}]}, "isn't in your briefing"),
    ({"rules": [dict(GOOD["rules"][0], status="ignored"), GOOD["rules"][1]]}, "status must be"),
    ({"rules": [dict(GOOD["rules"][0], note=""), GOOD["rules"][1]]}, "say how you applied it"),
    ({"key_decisions": []}, "key_decisions is empty"),
    ({"what_i_did": " "}, "what_i_did is empty"),
    ({"open_issues": None}, "open_issues must be a list"),
])
def test_incomplete_summaries_are_rejected(change, expect):
    problems = check_summary({**GOOD, **change}, RULES)
    assert any(expect in p for p in problems), problems


def test_missing_summary_is_rejected():
    assert check_summary(None, []) == ["work_summary is missing"]


def test_summary_schema_is_required_and_fits_structured_outputs():
    from app.adapters.models import strict_schema
    from app.workers.script import DRAFT_SCHEMA

    s = with_summary(DRAFT_SCHEMA)
    assert "work_summary" in s["required"] and "work_summary" not in DRAFT_SCHEMA["properties"]
    strict = strict_schema(s)
    ws = strict["properties"]["work_summary"]
    assert ws["additionalProperties"] is False and "rules" in ws["required"]


def test_code_stages_get_a_factual_summary_from_their_log():
    entries = [{"msg": "claimed"}, {"msg": "verified render bytes", "render_id": 3, "sha256": "abc"},
               {"msg": "transient failure", "error": "timeout"}, {"msg": "completed"}]
    s = code_summary("render", entries, outcome="blocked", detail="operator: disk full")
    assert s["what_i_did"].startswith("render: verified render bytes (render_id=3")
    assert s["problems_fixes"] == ["transient failure: timeout"] and s["open_issues"] == ["operator: disk full"]
    assert s["rules"] == [] and s["lesson_proposed"] is None


def test_briefing_text_names_every_rule_and_the_order_of_authority():
    b = Briefing("script", rules=[Hit("L-0001", "lesson", "Lesson L-0001", "Keep captions short.", True, 0.1),
                                  Hit("playbook:choose-the-format", "playbook", "Choose the format", "Pick one.",
                                      True, 0.05)],
                 context=[Hit("note:review-4", "editor_note", "Agent 4 final review defect on CS-001",
                              "Defect: caption over face", False, 0.02)],
                 handoffs=[{"stage": "research", "outcome": "succeeded", "what_i_did": "Verified the dodge.",
                            "open_issues": ["no page number"]}], mode="hybrid")
    t = b.text()
    assert "[L-0001] (approved lesson)" in t and "[playbook:choose-the-format] (house rule)" in t
    assert "editor's notes on this Short first" in t and "[note:review-4]" in t
    assert "- research (succeeded): Verified the dodge. Open issues: no page number" in t
    assert t.endswith(INSTRUCTIONS) and b.rule_ids == ["L-0001", "playbook:choose-the-format"]
    assert "report rules as []" in Briefing("script").text()
