"""Approved research sources, with a fake HTTP layer (no network)."""
import pytest

from app.adapters.approved_sources import (ApprovedSources, approved_domain, gather_approved, is_tv,
                                           parse_comic_lead, source_type_for)
from app.adapters.http import ProviderError

GCD_ISSUE = {
    "api_url": "https://www.comics.org/api/issue/17486/", "key_date": "1962-08-00", "indicia_publisher": "Atlas",
    "story_set": [
        {"type": "cover", "title": "", "synopsis": "cover", "first_line": ""},
        {"type": "comic story", "title": "Spider-Man!", "feature": "Spider-Man", "sequence_number": 1,
         "page_count": "11.000", "script": "Stan Lee", "pencils": "Steve Ditko",
         "first_line": "LIKE COSTUMED HEROES?", "characters": "Spider-Man [Peter Parker]; Flash Thompson",
         "synopsis": "Bitten by a radioactive spider, Peter Parker gains amazing powers.", "notes": "", "keywords": ""},
    ],
}


def routes(table):
    calls = []

    def get(provider, url, headers, timeout, not_found_ok=False):
        calls.append((provider, url, headers))
        for key, value in table.items():
            if key in url:
                if isinstance(value, Exception):
                    raise value
                return value
        return None
    return get, calls


def src(get):
    return ApprovedSources(contact="ops@example.org", timeout=5, max_chars=4000, get=get)


def test_domains_and_types():
    assert approved_domain("https://www.comics.org/issue/1/") == "comics.org"
    assert approved_domain("https://en.wikipedia.org/wiki/X") == "wikipedia.org"
    assert approved_domain("https://notcomics.org.evil.com/x") is None
    assert approved_domain("https://www.instagram.com/x") is None
    assert source_type_for("https://www.wikidata.org/wiki/Q1") == "database"
    assert source_type_for("https://www.tvmaze.com/shows/1") == "secondary"


def test_comic_lead_parsing_and_tv_detection():
    assert parse_comic_lead("Amazing Fantasy #15, Peter discovers his reflexes").series == "Amazing Fantasy"
    tmnt = parse_comic_lead("IDW TMNT #1, origin")
    assert (tmnt.series, tmnt.number, tmnt.publisher_hint) == ("Teenage Mutant Ninja Turtles", "1", "IDW")
    assert parse_comic_lead("no issue number here") is None
    assert is_tv("Invincible", "Mark vs. Omni-Man") and not is_tv("Spider-Man (2002)", "Peter vs. Flash")


def test_gcd_record_keeps_synopsis_and_drops_the_comics_own_words():
    get, calls = routes({"comics.org/api/series/name/Amazing%20Fantasy/issue/15/": {"results": [GCD_ISSUE]}})
    (s,) = src(get).gcd_issues(parse_comic_lead("Amazing Fantasy #15"))
    assert s.url == "https://www.comics.org/issue/17486/"
    assert "Synopsis: Bitten by a radioactive spider" in s.text and "Flash Thompson" in s.text
    assert "LIKE COSTUMED HEROES" not in s.text            # first_line is the comic's own text
    assert "ComicSpyResearch/0.1 (ops@example.org)" == calls[0][2]["user-agent"]


def test_gcd_publisher_hint_picks_the_right_series():
    mirage = dict(GCD_ISSUE, api_url="https://www.comics.org/api/issue/1/", indicia_publisher="Mirage Studios",
                  key_date="1984-05-00")
    idw = dict(GCD_ISSUE, api_url="https://www.comics.org/api/issue/2/", indicia_publisher="IDW Publishing",
               key_date="2011-08-00")
    get, _ = routes({"comics.org/api/series/name/": {"results": [mirage, idw]}})
    (s,) = src(get).gcd_issues(parse_comic_lead("IDW TMNT #1"), limit=1)
    assert s.url.endswith("/issue/2/")


def test_wikipedia_keeps_lead_and_plot_sections():
    text = "Lead paragraph.\n\n== Plot ==\nPeter dodges Flash.\n\n== Cast ==\nTobey Maguire\n\n== Reception ==\nGood."
    get, _ = routes({"list=search": {"query": {"search": [{"title": "Spider-Man (2002 film)"}]}},
                     "prop=extracts": {"query": {"pages": [{"extract": text}]}}})
    s = src(get).wikipedia("Spider-Man 2002 film")
    assert s.url == "https://en.wikipedia.org/wiki/Spider-Man_%282002_film%29"
    assert "Peter dodges Flash." in s.text and "Lead paragraph." in s.text
    assert "Tobey Maguire" not in s.text and "Reception" not in s.text


def test_wikidata_renders_facts_with_labels():
    entity = {"labels": {"en": {"value": "Amazing Fantasy #15"}},
              "descriptions": {"en": {"value": "comic book issue"}},
              "claims": {"P577": [{"mainsnak": {"datavalue": {"value": {"time": "+1962-08-00T00:00:00Z"}}}}],
                         "P674": [{"mainsnak": {"datavalue": {"value": {"id": "Q79037"}}}}]}}
    get, _ = routes({"wbsearchentities": {"search": [{"id": "Q1"}]},
                     "ids=Q1&": {"entities": {"Q1": entity}},
                     "ids=Q79037": {"entities": {"Q79037": {"labels": {"en": {"value": "Spider-Man"}}}}}})
    s = src(get).wikidata("Amazing Fantasy 15")
    assert s.url == "https://www.wikidata.org/wiki/Q1"
    assert "publication date: 1962-08-00" in s.text and "characters: Spider-Man" in s.text


def test_gather_records_failures_and_keeps_going():
    get, _ = routes({
        "comics.org": ProviderError("gcd", "transient", "rate limited", 429),
        "list=search": {"query": {"search": [{"title": "Amazing Fantasy"}]}},
        "prop=extracts": {"query": {"pages": [{"extract": "Lead.\n\n== Publication history ==\nIssue 15 debuted Spider-Man."}]}},
        "wbsearchentities": {"search": []},
        "openlibrary.org": {"docs": [{"key": "/works/OL1W", "title": "Marvel Masterworks: The Amazing Spider-Man",
                                      "publisher": ["Marvel"], "first_publish_year": 2003}]},
    })
    run = gather_approved(src(get), film="Spider-Man (2002)", clip_title="Peter vs. Flash",
                          comic_lead="Amazing Fantasy #15, x", character="Peter Parker")
    assert any("Grand Comics Database" in f and "rate limited" in f for f in run.failed_queries)
    assert any(q.startswith("Wikidata") for q in run.empty_queries)
    assert {approved_domain(s.url) for s in run.sources} == {"wikipedia.org", "openlibrary.org"}
    assert [s.source_id for s in run.sources] == [f"S{i}" for i in range(1, len(run.sources) + 1)]
    assert run.calls == 6                                   # TVmaze only for TV moments


def test_auth_errors_are_not_swallowed():
    get, _ = routes({"comics.org": ProviderError("gcd", "auth", "bad credentials", 401)})
    with pytest.raises(ProviderError):
        gather_approved(src(get), film="F (2002)", clip_title="c", comic_lead="Batman #1", character="x")


def test_gcd_fetches_the_full_record_when_search_returns_a_summary():
    summary = {"api_url": "https://www.comics.org/api/issue/17486/", "key_date": "1962-08-00",
               "publication_date": "September 1962"}
    get, calls = routes({"comics.org/api/series/name/": {"results": [summary]},
                         "comics.org/api/issue/17486/": GCD_ISSUE})
    (s,) = src(get).gcd_issues(parse_comic_lead("Amazing Fantasy #15"))
    assert "Synopsis: Bitten by a radioactive spider" in s.text and "Publication date: September 1962" in s.text
    assert any("/api/issue/17486/" in url for _, url, _ in calls)


def test_character_article_mapping():
    from app.adapters.approved_sources import character_article
    assert character_article("Peter Parker", "") == "Spider-Man"
    assert character_article("Bruce Wayne", "") == "Batman"
