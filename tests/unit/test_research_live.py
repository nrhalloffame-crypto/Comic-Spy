"""Live research (Agent 1) without network: adapters with fake transports, brief building, merging."""
import io
import json
import urllib.error

import pytest

from app.adapters import http
from app.adapters.deep_research import FirecrawlClient, SearchRun, WebSource, gather
from app.adapters.http import ProviderError
from app.adapters.models import ClaudeClient, strict_schema
from app.workers.research import BRIEF_SCHEMA
from app.workers.research import Lead, build_live_brief, merge_confirmations, quote_in_source, user_prompt

LEAD = Lead("CS-001", 1, "Peter Parker", "Marvel", "What Peter's first dodge tells him about his new reflexes",
            "Opening exchanges with Flash", "Amazing Fantasy #15, Peter discovers his reflexes",
            "Spider-Man (2002)", "Peter vs. Flash", "https://www.youtube.com/watch?v=jM7Eou4bV-Q")

S1 = WebSource("S1", "q1", "https://en.wikipedia.org/wiki/Spider-Man_(2002_film)", "Spider-Man (2002) plot",
               "Plot summary", "In the school hallway, Flash Thompson swings at Peter, who dodges every punch "
                               "with his new reflexes before knocking Flash across the hall.")
S2 = WebSource("S2", "q2", "https://www.comics.org/issue/17486/", "Amazing Fantasy #15",
               "", "After the spider bite, Peter discovers he can cling to walls and leap great distances.")


def draft(**over):
    d = {
        "claims": [{
            "statement": "Peter dodges Flash's punches using reflexes from the spider bite.",
            "kind": "observation",
            "screen": {"release_or_cut": "theatrical cut", "timestamp_start": None,
                       "scene_locator": "school hallway, after Flash swings"},
            "comic": {"title": "Amazing Fantasy", "issue": "15", "continuity": "Earth-616",
                      "page": None, "scene_locator": "after the bite, Peter tests his powers"},
            "screen_shows": "Peter dodges a series of punches.",
            "comic_shows": "Peter discovers new abilities after the bite.",
            "findings": [
                {"source_id": "S1", "excerpt": "Flash Thompson swings at Peter, who dodges every punch",
                 "source_type": "firsthand_screen", "relation": "supports"},
                {"source_id": "S2", "excerpt": "Peter discovers he can cling to walls",
                 "source_type": "database", "relation": "supports"},
                {"source_id": "S2", "excerpt": "Peter dodges a car on page 4", "source_type": "database",
                 "relation": "supports"},            # not in the page: must be dropped
                {"source_id": "S9", "excerpt": "anything", "source_type": "other", "relation": "supports"},
            ],
            "gap": "Watch the linked clip for the first dodge; open AF #15 to the powers sequence.",
        }],
        "supported_comparison": "Both show Peter discovering heightened abilities right after the bite.",
        "observations": ["Peter dodges in the hallway."], "interpretations": [],
        "unsupported_ideas": ["Flash appears in the same comic scene"], "lesson_note": "Plot pages located the scene.",
    }
    d.update(over)
    return d


def test_quote_check_is_whitespace_and_case_tolerant():
    assert quote_in_source("flash THOMPSON swings   at Peter", S1)
    assert not quote_in_source("Peter swings at Flash", S1)
    assert not quote_in_source("Peter", S1)  # too short to prove anything


def test_live_brief_keeps_only_quoted_findings_and_never_self_verifies():
    run = SearchRun(sources=[S1, S2], empty_queries=["q3"], failed_queries=["q4 (timeout)"], calls=4)
    brief, notes = build_live_brief(LEAD, draft(), run)
    assert brief.status == "needs_research"
    (c,) = brief.claims
    assert c.claim_id == "CS-001-C01" and c.status.value == "needs_research"
    assert [f.url for f in c.findings] == [S1.url, S2.url]
    assert [f.source_type for f in c.findings] == ["secondary", "database"]   # set by the site, not the model
    assert sorted(notes["dropped_unquoted_findings"]) == ["C01:S2", "C01:S9"]
    assert c.gap.startswith("First-hand check needed:")
    assert c.screen.timestamp_start is None and c.screen.scene_locator
    assert any(s.startswith("lookup failed: q4") for s in brief.failed_searches)
    assert any(s.startswith("nothing found: q3") for s in brief.failed_searches)
    assert any("no idea supported" in s for s in brief.failed_searches)


def test_claim_without_quotes_says_so():
    d = draft()
    d["claims"][0]["findings"] = []
    brief, _ = build_live_brief(LEAD, d, SearchRun(sources=[S1]))
    assert brief.claims[0].gap.startswith("First-hand check needed: No quoted source")


def _conf(**kw):
    base = {"claim_key": "CS-001-C01", "decision": "confirmed", "screen_release": "Movieclips upload",
            "screen_start": "0:41", "screen_end": "0:47", "screen_shows": "Peter dodges three punches",
            "comic_page": "4", "comic_panel": "2", "comic_shows": "Peter feels his new reflexes",
            "note": None, "confirmed_by": "heka"}
    base.update(kw)
    return base


def test_merge_confirmed_claim_verifies_brief():
    brief, _ = build_live_brief(LEAD, draft(), SearchRun(sources=[S1, S2]))
    merged = merge_confirmations(brief, [_conf()], LEAD)
    assert merged.status == "verified"
    (c,) = merged.claims
    assert c.status.value == "verified" and c.gap is None
    assert c.screen.timestamp_start == "0:41" and c.comic.page == "4"
    kinds = [f.source_type for f in c.findings]
    assert kinds[-2:] == ["firsthand_screen", "firsthand_comic"] and "heka" in c.findings[-1].excerpt


def test_merge_rejected_claim_cannot_verify_alone():
    d = draft()
    second = json.loads(json.dumps(d["claims"][0]))
    second["statement"] = "Second claim"
    d["claims"].append(second)
    brief, _ = build_live_brief(LEAD, d, SearchRun(sources=[S1, S2]))
    only_rejected = merge_confirmations(
        brief, [_conf(claim_key="CS-001-C02", decision="rejected", note="Not in the clip")], LEAD)
    assert only_rejected.status == "needs_research"         # C01 still open
    assert only_rejected.claims[1].status.value == "unsupported"
    both = merge_confirmations(brief, [_conf(), _conf(claim_key="CS-001-C02", decision="rejected", note="no")], LEAD)
    assert both.status == "verified"
    all_rejected = merge_confirmations(brief, [_conf(decision="rejected", note="no"),
                                               _conf(claim_key="CS-001-C02", decision="rejected", note="no")], LEAD)
    assert all_rejected.status == "needs_research"          # nothing verified: still a research problem


def test_merge_without_confirmations_is_none():
    brief, _ = build_live_brief(LEAD, draft(), SearchRun(sources=[S1]))
    assert merge_confirmations(brief, [], LEAD) is None


def test_prompt_lists_every_source():
    p = user_prompt(LEAD, [S1, S2])
    assert "=== S1" in p and "=== S2" in p and LEAD.clip_url in p


# --- adapters -----------------------------------------------------------------

def test_claude_client_uses_structured_outputs_and_costs():
    seen = {}

    def transport(provider, url, payload, headers, timeout):
        seen.update(payload=payload, headers=headers)
        return {"model": "claude-sonnet-5-5", "stop_reason": "end_turn",
                "usage": {"input_tokens": 100_000, "output_tokens": 2_000},
                "content": [{"type": "text", "text": '{"ok": true}'}]}

    c = ClaudeClient("sk-test", "claude-sonnet-5-5", timeout=5, usd_per_mtok_in=2, usd_per_mtok_out=10,
                     transport=transport)
    r = c.structured(system="s", user="u", schema={"type": "object", "properties": {"ok": {"type": "boolean"}}})
    assert r.data == {"ok": True} and r.usage.cost_usd == pytest.approx(0.22)
    fmt = seen["payload"]["output_config"]["format"]
    assert fmt["type"] == "json_schema" and fmt["schema"]["additionalProperties"] is False
    assert "tool_choice" not in seen["payload"] and "tools" not in seen["payload"]
    assert seen["headers"]["x-api-key"] == "sk-test"


@pytest.mark.parametrize("resp,detail", [
    ({"stop_reason": "max_tokens", "content": [{"type": "text", "text": '{"a"'}]}, "cut off"),
    ({"stop_reason": "refusal", "content": []}, "declined"),
    ({"stop_reason": "end_turn", "content": [{"type": "text", "text": "not json"}]}, "not JSON"),
])
def test_claude_client_unusable_replies_keep_their_cost(resp, detail):
    resp = {"usage": {"input_tokens": 1_000_000, "output_tokens": 0}, **resp}
    c = ClaudeClient("k", "m", timeout=5, usd_per_mtok_in=2, usd_per_mtok_out=10, transport=lambda *a: resp)
    with pytest.raises(ProviderError) as e:
        c.structured(system="s", user="u", schema={"type": "object"})
    assert e.value.kind == "request" and detail in e.value.detail and e.value.cost == pytest.approx(2.0)


def _nodes(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _nodes(v)
    elif isinstance(node, list):
        for v in node:
            yield from _nodes(v)


def test_brief_schema_fits_structured_outputs_subset():
    s = strict_schema(BRIEF_SCHEMA)

    def objects(node):
        if isinstance(node, dict):
            if node.get("type") == "object":
                yield node
            for v in node.values():
                yield from objects(v)
        elif isinstance(node, list):
            for v in node:
                yield from objects(v)

    found = list(objects(s))
    assert found and all(o["additionalProperties"] is False for o in found)
    assert "maxItems" not in json.dumps(s)
    assert not any(isinstance(n.get("type"), list) for n in _nodes(s))
    page = s["properties"]["claims"]["items"]["properties"]["comic"]["properties"]["page"]
    assert page["anyOf"] == [{"type": "string"}, {"type": "null"}]
    assert "maxItems" in json.dumps(BRIEF_SCHEMA)  # the original isn't modified


def test_missing_keys_are_auth_errors():
    with pytest.raises(ProviderError) as e:
        ClaudeClient("", "m", timeout=1, usd_per_mtok_in=1, usd_per_mtok_out=1)
    assert e.value.kind == "auth"
    with pytest.raises(ProviderError):
        FirecrawlClient("", timeout=1)


def test_gather_dedupes_and_separates_failed_from_empty():
    calls = []

    def transport(provider, url, payload, headers, timeout):
        q = payload["query"]
        calls.append(q)
        if q == "boom":
            raise ProviderError("firecrawl", "transient", "timeout")
        if q == "empty":
            return {"success": True, "data": {"web": []}}
        return {"success": True, "data": {"web": [
            {"url": "https://a.example/x#frag", "title": "A", "markdown": "page text " * 400},
            {"url": "https://a.example/x", "title": "dup", "markdown": "dup"}]}}

    client = FirecrawlClient("fc-test", timeout=5, transport=transport)
    run = gather(client, ["one", "boom", "empty", "two"], per_query=3, max_chars=100)
    assert calls == ["one", "boom", "empty", "two"] and run.calls == 4
    assert [s.source_id for s in run.sources] == ["S1"] and len(run.sources[0].text) == 100
    assert run.failed_queries == ["boom (timeout)"] and run.empty_queries == ["empty", "two"]


def test_gather_stops_on_quota():
    def transport(*a):
        raise ProviderError("firecrawl", "quota", "Payment required", 402)
    with pytest.raises(ProviderError) as e:
        gather(FirecrawlClient("k", timeout=1, transport=transport), ["q"], per_query=1, max_chars=10)
    assert e.value.kind == "quota"


@pytest.mark.parametrize("status,body,kind", [
    (401, {"error": {"message": "invalid x-api-key"}}, "auth"),
    (400, {"error": {"message": "Your credit balance is too low"}}, "quota"),
    (402, {"error": "Payment Required"}, "quota"),
    (429, {"error": {"message": "rate limited"}}, "transient"),
    (529, {"error": {"message": "overloaded"}}, "transient"),
    (400, {"error": {"message": "bad schema"}}, "request"),
])
def test_http_errors_are_sorted(monkeypatch, status, body, kind):
    def fake_urlopen(req, timeout):
        raise urllib.error.HTTPError(req.full_url, status, "x", {}, io.BytesIO(json.dumps(body).encode()))
    monkeypatch.setattr(http.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(ProviderError) as e:
        http.post_json("p", "https://api.example/x", {}, {"x-api-key": "secret-key"}, 1)
    assert e.value.kind == kind and "secret-key" not in str(e.value)


def test_network_failure_is_transient(monkeypatch):
    def fake_urlopen(req, timeout):
        raise urllib.error.URLError("connection refused")
    monkeypatch.setattr(http.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(ProviderError) as e:
        http.post_json("p", "https://api.example/x", {}, {}, 1)
    assert e.value.kind == "transient"


# --- comic side verified from sources (option C) ---------------------------------

from app.workers.research import comic_sources_check  # noqa: E402

S3 = WebSource("S3", "q3", "https://www.wikidata.org/wiki/Q123", "Wikidata: Amazing Fantasy #15", "",
               "Peter, distracted after the bite, leaps clear of an oncoming car and lands on a wall.")


S4 = WebSource("S4", "q4", "https://www.tvmaze.com/shows/1", "TVmaze", "", "Peter leaps from a car in the pilot.")


def _brief_with(sources_findings):
    d = draft()
    d["claims"][0]["findings"] = sources_findings
    return build_live_brief(LEAD, d, SearchRun(sources=[S1, S2, S3]))[0]


def test_two_websites_with_a_database_qualify():
    brief = _brief_with([
        {"source_id": "S2", "excerpt": "Peter discovers he can cling to walls", "source_type": "database",
         "relation": "supports"},
        {"source_id": "S3", "excerpt": "leaps clear of an oncoming car", "source_type": "database",
         "relation": "supports"}])
    ok, why = comic_sources_check(brief.claims[0])
    assert ok and "Grand Comics Database" in why and "Wikidata" in why


def test_one_website_or_no_database_does_not_qualify():
    same_site = _brief_with([
        {"source_id": "S2", "excerpt": "Peter discovers he can cling to walls", "source_type": "database",
         "relation": "supports"},
        {"source_id": "S2", "excerpt": "leap great distances", "source_type": "database", "relation": "supports"}])
    assert comic_sources_check(same_site.claims[0])[0] is False
    d = draft()
    d["claims"][0]["findings"] = [
        {"source_id": "S1", "excerpt": "Flash Thompson swings at Peter", "source_type": "database",
         "relation": "supports"},
        {"source_id": "S4", "excerpt": "Peter leaps from a car in the pilot", "source_type": "database",
         "relation": "supports"}]
    no_db = build_live_brief(LEAD, d, SearchRun(sources=[S1, S4]))[0]
    ok, why = comic_sources_check(no_db.claims[0])
    assert not ok and "Grand Comics Database, Wikidata or Open Library" in why   # model's label is ignored


def test_merge_from_sources_verifies_without_a_page():
    brief = _brief_with([
        {"source_id": "S2", "excerpt": "Peter discovers he can cling to walls", "source_type": "database",
         "relation": "supports"},
        {"source_id": "S3", "excerpt": "leaps clear of an oncoming car", "source_type": "database",
         "relation": "supports"}])
    merged = merge_confirmations(brief, [_conf(comic_basis="sources", comic_page=None, comic_panel=None,
                                               comic_shows=None)], LEAD)
    assert merged.status == "verified"
    (c,) = merged.claims
    assert c.comic.page is None and c.comic.scene_locator
    assert c.comic_shows == "Peter discovers new abilities after the bite."   # the brief's paraphrase
    assert [f.source_type for f in c.findings].count("firsthand_comic") == 0
    assert c.findings[-1].source_type == "firsthand_screen"


def test_merge_from_sources_keeps_claim_open_when_rule_fails():
    brief = _brief_with([
        {"source_id": "S2", "excerpt": "Peter discovers he can cling to walls", "source_type": "database",
         "relation": "supports"}])
    merged = merge_confirmations(brief, [_conf(comic_basis="sources", comic_page=None)], LEAD)
    assert merged.status == "needs_research"
    assert merged.claims[0].status.value == "needs_research"
    assert "can't be verified from sources" in merged.claims[0].gap


def test_research_prompt_forbids_comic_wording():
    from app.workers.research import SYSTEM_PROMPT
    assert "Never reproduce the comic's own dialogue" in SYSTEM_PROMPT


def test_unapproved_sites_are_never_evidence():
    rogue = WebSource("S1", "q", "https://www.instagram.com/reel/x/", "caption", "",
                      "Peter effortlessly dodges Flash's punches on screen.")
    d = draft()
    d["claims"][0]["findings"] = [{"source_id": "S1", "excerpt": "Peter effortlessly dodges Flash's punches",
                                   "source_type": "database", "relation": "supports"}]
    brief, notes = build_live_brief(LEAD, d, SearchRun(sources=[rogue]))
    assert brief.claims[0].findings == [] and notes["dropped_unquoted_findings"] == ["C01:S1"]
