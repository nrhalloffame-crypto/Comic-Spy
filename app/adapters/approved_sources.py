"""Approved research sources (decision 0001, 2026-11-20): the research agent reads only these five
sites, through their official APIs, never by scraping pages.

  Grand Comics Database  comics.org/api      CC BY-SA 4.0   issue + story records (indexed from real copies)
  Wikipedia              MediaWiki API       CC BY-SA       plot and publication sections
  Wikidata               Wikibase API        CC0            structured facts about issues and films
  Open Library           search.json         CC0            which books and collections exist
  TVmaze                 api.tvmaze.com      CC BY-SA       TV show and episode summaries (TV moments only)

Each source becomes a WebSource whose text is what the agent may quote. Text that would reproduce a
comic's own words (GCD's `first_line`) is left out. Attribution: every source keeps its URL and the
brief records it; Comic Spy credits these sites wherever their facts are used.
"""
from __future__ import annotations

import html
import re
import urllib.parse
from dataclasses import dataclass, field

from app.adapters.deep_research import SearchRun, WebSource
from app.adapters.http import ProviderError, get_json

# domain -> (name, how the two-source rule counts it)
APPROVED = {
    "comics.org": ("Grand Comics Database", "database"),
    "wikidata.org": ("Wikidata", "database"),
    "openlibrary.org": ("Open Library", "database"),
    "wikipedia.org": ("Wikipedia", "secondary"),
    "tvmaze.com": ("TVmaze", "secondary"),
}


def approved_domain(url: str) -> str | None:
    host = re.sub(r"^[a-z]+://", "", url.lower()).split("/")[0].split(":")[0]
    for d in APPROVED:
        if host == d or host.endswith("." + d):
            return d
    return None


def source_type_for(url: str) -> str | None:
    d = approved_domain(url)
    return APPROVED[d][1] if d else None


@dataclass(frozen=True)
class ComicRef:
    series: str
    number: str
    publisher_hint: str | None = None   # filters same-named series (Mirage vs IDW TMNT)


# How the slate names a series -> (GCD series name, publisher to prefer)
SERIES_ALIASES = {
    "mirage tmnt": ("Teenage Mutant Ninja Turtles", "Mirage"),
    "idw tmnt": ("Teenage Mutant Ninja Turtles", "IDW"),
}
TV_TITLES = {"invincible"}


def parse_comic_lead(lead: str) -> ComicRef | None:
    """'Amazing Fantasy #15, Peter discovers…' -> ComicRef('Amazing Fantasy', '15')."""
    m = re.search(r"([A-Z][\w'’:.&\- ]+?)\s*(?:\(\d{4}\))?\s*#\s*([\w.\-/]+)", lead)
    if not m:
        return None
    series, number = m.group(1).strip(), m.group(2).strip()
    alias = SERIES_ALIASES.get(series.lower())
    return ComicRef(alias[0], number, alias[1]) if alias else ComicRef(series, number)


def is_tv(film: str, clip_title: str) -> bool:
    return (film.strip().lower() in TV_TITLES
            or bool(re.search(r"\b(series|season|episode|tv)\b", f"{film} {clip_title}", re.I)))


def _clean(text: str) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", " ", text or ""))
    return re.sub(r"\s+", " ", text).strip()


@dataclass
class ApprovedSources:
    contact: str                     # Wikimedia requires an identifying User-Agent with contact info
    timeout: float
    max_chars: int
    gcd_auth: tuple[str, str] | None = None
    get: callable = field(default=get_json)

    @property
    def _ua(self) -> dict[str, str]:
        return {"user-agent": f"ComicSpyResearch/0.1 ({self.contact})"}

    # -- Grand Comics Database --------------------------------------------------------
    def gcd_issues(self, ref: ComicRef, limit: int = 2) -> list[WebSource]:
        name = urllib.parse.quote(ref.series)
        num = urllib.parse.quote(ref.number)
        headers = dict(self._ua)
        if self.gcd_auth:
            import base64
            token = base64.b64encode(f"{self.gcd_auth[0]}:{self.gcd_auth[1]}".encode()).decode()
            headers["authorization"] = f"Basic {token}"
        data = self.get("gcd", f"https://www.comics.org/api/series/name/{name}/issue/{num}/?format=json",
                        headers, self.timeout, not_found_ok=True)
        issues = (data or {}).get("results", data) if isinstance(data, dict) else (data or [])
        if isinstance(issues, dict):
            issues = [issues]
        if ref.publisher_hint:
            hinted = [i for i in issues if ref.publisher_hint.lower() in
                      f"{i.get('indicia_publisher', '')} {i.get('brand_emblem', '')}".lower()]
            issues = hinted or issues
        out = []
        for issue in sorted(issues, key=lambda i: str(i.get("key_date") or "9999"))[:limit]:
            if "story_set" not in issue and issue.get("api_url"):
                # search results are summaries; the full record carries the stories and characters
                api = issue["api_url"].split("?")[0]
                full = self.get("gcd", f"{api}?format=json", headers, self.timeout, not_found_ok=True)
                issue = {**issue, **(full or {})}
            out.append(self._gcd_source(issue, ref))
        return [s for s in out if s]

    def _gcd_source(self, issue: dict, ref: ComicRef) -> WebSource | None:
        url = issue.get("api_url") or ""
        if not url:
            return None
        lines = [f"{issue.get('series_name') or ref.series} #{issue.get('descriptor') or issue.get('number') or ref.number}"
                 f" ({issue.get('key_date') or 'date unknown'})",
                 f"Publication date: {issue.get('publication_date') or issue.get('key_date') or 'unknown'}",
                 f"Publisher: {issue.get('indicia_publisher') or ''}"]
        if issue.get("notes"):
            lines.append(f"Issue notes: {_clean(issue['notes'])}")
        for st in issue.get("story_set") or []:
            if st.get("type") not in ("comic story", "story"):
                continue
            parts = [f"Story (sequence {st.get('sequence_number')}): {st.get('title') or '(untitled)'}",
                     f"feature: {st.get('feature') or '-'}", f"pages: {st.get('page_count') or '?'}"]
            for k in ("script", "pencils", "inks"):
                if st.get(k):
                    parts.append(f"{k}: {_clean(st[k])}")
            lines.append("; ".join(parts))
            if st.get("characters"):
                lines.append(f"Characters: {_clean(st['characters'])}")
            if st.get("synopsis"):                       # first_line is the comic's own text: never kept
                lines.append(f"Synopsis: {_clean(st['synopsis'])}")
            if st.get("notes"):
                lines.append(f"Story notes: {_clean(st['notes'])}")
            if st.get("keywords"):
                lines.append(f"Keywords: {_clean(st['keywords'])}")
        web = url.replace("/api/issue/", "/issue/").split("?")[0]
        return WebSource("", "gcd", web, f"GCD: {lines[0]}", "Grand Comics Database issue record",
                         "\n".join(lines)[: self.max_chars])

    # -- Wikipedia ----------------------------------------------------------------------
    def wikipedia(self, query: str, sections: tuple[str, ...] = ("Plot", "Synopsis", "Publication history",
                                                              "Contents", "Story")) -> WebSource | None:
        base = "https://en.wikipedia.org/w/api.php"
        q = urllib.parse.urlencode({"action": "query", "list": "search", "srsearch": query, "srlimit": 1,
                                    "format": "json", "formatversion": 2})
        hits = (self.get("wikipedia", f"{base}?{q}", self._ua, self.timeout) or {}).get("query", {}).get("search", [])
        if not hits:
            return None
        title = hits[0]["title"]
        q = urllib.parse.urlencode({"action": "query", "prop": "extracts", "explaintext": 1,
                                    "exsectionformat": "wiki", "titles": title, "redirects": 1,
                                    "format": "json", "formatversion": 2})
        pages = (self.get("wikipedia", f"{base}?{q}", self._ua, self.timeout) or {}).get("query", {}).get("pages", [])
        text = (pages[0].get("extract") if pages else "") or ""
        text = self._pick_sections(text, sections)
        url = "https://en.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_"))
        return WebSource("", query, url, f"Wikipedia: {title}", "", text[: self.max_chars]) if text else None

    @staticmethod
    def _pick_sections(text: str, wanted: tuple[str, ...]) -> str:
        parts = re.split(r"\n(={2,3}\s*[^=\n]+?\s*={2,3})\n", "\n" + text)
        lead = parts[0].strip()
        picked = [lead[:1500]]
        for i in range(1, len(parts) - 1, 2):
            heading = parts[i].strip("= ").strip()
            if any(heading.lower().startswith(w.lower()) for w in wanted):
                picked.append(f"{heading}:\n{parts[i + 1].strip()}")
        return "\n\n".join(p for p in picked if p)

    # -- Wikidata -----------------------------------------------------------------------
    PROPS = {"P577": "publication date", "P179": "part of the series", "P123": "publisher",
             "P50": "author", "P110": "illustrator", "P674": "characters", "P1191": "first performance",
             "P4584": "first appearance", "P144": "based on", "P57": "director", "P162": "producer"}

    def wikidata(self, query: str) -> WebSource | None:
        base = "https://www.wikidata.org/w/api.php"
        q = urllib.parse.urlencode({"action": "wbsearchentities", "search": query, "language": "en",
                                    "limit": 1, "format": "json"})
        hits = (self.get("wikidata", f"{base}?{q}", self._ua, self.timeout) or {}).get("search", [])
        if not hits:
            return None
        qid = hits[0]["id"]
        q = urllib.parse.urlencode({"action": "wbgetentities", "ids": qid, "props": "labels|descriptions|claims",
                                    "languages": "en", "format": "json"})
        ent = (self.get("wikidata", f"{base}?{q}", self._ua, self.timeout) or {}).get("entities", {}).get(qid, {})
        label = ent.get("labels", {}).get("en", {}).get("value", qid)
        lines = [f"{label}: {ent.get('descriptions', {}).get('en', {}).get('value', '')}"]
        refs: dict[str, list[str]] = {}
        for pid, name in self.PROPS.items():
            for c in ent.get("claims", {}).get(pid, [])[:8]:
                v = c.get("mainsnak", {}).get("datavalue", {}).get("value")
                if isinstance(v, dict) and v.get("id"):
                    refs.setdefault(name, []).append(v["id"])
                elif isinstance(v, dict) and v.get("time"):
                    lines.append(f"{name}: {v['time'].lstrip('+')[:10]}")
        ids = sorted({i for v in refs.values() for i in v})[:40]
        names = {}
        if ids:
            q = urllib.parse.urlencode({"action": "wbgetentities", "ids": "|".join(ids), "props": "labels",
                                        "languages": "en", "format": "json"})
            for i, e in ((self.get("wikidata", f"{base}?{q}", self._ua, self.timeout) or {}).get("entities", {})).items():
                names[i] = e.get("labels", {}).get("en", {}).get("value", i)
        for name, vals in refs.items():
            lines.append(f"{name}: {', '.join(names.get(v, v) for v in vals)}")
        return WebSource("", query, f"https://www.wikidata.org/wiki/{qid}", f"Wikidata: {label}", "",
                         "\n".join(lines)[: self.max_chars])

    # -- Open Library ---------------------------------------------------------------------
    def open_library(self, query: str, limit: int = 6) -> WebSource | None:
        q = urllib.parse.urlencode({"q": query, "limit": limit,
                                    "fields": "key,title,subtitle,publisher,first_publish_year,isbn"})
        docs = (self.get("openlibrary", f"https://openlibrary.org/search.json?{q}", self._ua, self.timeout)
                or {}).get("docs", [])
        if not docs:
            return None
        lines = []
        for d in docs:
            title = d.get("title", "") + (f": {d['subtitle']}" if d.get("subtitle") else "")
            pub = ", ".join((d.get("publisher") or [])[:2])
            isbn = (d.get("isbn") or [""])[0]
            lines.append(f"{title} ({pub}, first published {d.get('first_publish_year', '?')})"
                         f"{' ISBN ' + isbn if isbn else ''} https://openlibrary.org{d.get('key', '')}")
        url = "https://openlibrary.org/search?" + urllib.parse.urlencode({"q": query})
        return WebSource("", query, url, f"Open Library: {query}", "Books and collections", "\n".join(lines))

    # -- TVmaze ---------------------------------------------------------------------------
    def tvmaze(self, query: str) -> WebSource | None:
        q = urllib.parse.urlencode({"q": query})
        hits = self.get("tvmaze", f"https://api.tvmaze.com/search/shows?{q}", self._ua, self.timeout) or []
        if not hits:
            return None
        show = hits[0]["show"]
        eps = self.get("tvmaze", f"https://api.tvmaze.com/shows/{show['id']}/episodes", self._ua, self.timeout) or []
        lines = [f"{show.get('name')} ({show.get('premiered', '')[:4]}): {_clean(show.get('summary') or '')}"]
        for e in eps[:40]:
            if e.get("summary"):
                lines.append(f"S{e.get('season')}E{e.get('number')} {e.get('name')}: {_clean(e['summary'])}")
        return WebSource("", query, show.get("url") or "https://www.tvmaze.com", f"TVmaze: {show.get('name')}", "",
                         "\n".join(lines)[: self.max_chars])


CHARACTER_SECTIONS = ("Publication history", "Creation", "Fictional character biography", "Origin",
                      "Early years", "Character biography", "Biography")
HERO_NAMES = {"peter parker": "Spider-Man", "bruce wayne": "Batman", "mark grayson": "Invincible (character)",
              "leonardo": "Leonardo (Teenage Mutant Ninja Turtles)", "hellboy": "Hellboy"}


def character_article(character: str, comic_lead: str) -> str:
    """The Wikipedia article for the hero, e.g. 'Peter Parker' -> 'Spider-Man'."""
    return HERO_NAMES.get(character.strip().lower(), f"{character} comics character")


def gather_approved(src: ApprovedSources, *, film: str, clip_title: str, comic_lead: str,
                    character: str) -> SearchRun:
    """Collect sources from the approved sites only. Transient failures are recorded, not fatal."""
    run = SearchRun()
    ref = parse_comic_lead(comic_lead)
    film_title = re.sub(r"\s*\((\d{4})\)\s*$", r" \1 film", film)
    comic_query = f"{ref.series} {ref.number}" if ref else comic_lead.split(",")[0]
    steps: list[tuple[str, callable]] = []
    if ref:
        steps.append((f"Grand Comics Database: {ref.series} #{ref.number}", lambda: src.gcd_issues(ref)))
    hero = character_article(character, comic_lead)
    steps += [
        (f"Wikipedia: {comic_query}", lambda: src.wikipedia(comic_query)),
        (f"Wikipedia: {hero}", lambda: src.wikipedia(hero, sections=CHARACTER_SECTIONS)),
        (f"Wikidata: {comic_query}", lambda: src.wikidata(comic_query)),
        (f"Wikipedia: {film_title}", lambda: src.wikipedia(film_title)),
        (f"Open Library: {ref.series if ref else comic_query} {hero} collection",
         lambda: src.open_library(f"{ref.series if ref else comic_query} {hero.split(' (')[0]}")),
    ]
    if is_tv(film, clip_title):
        steps.append((f"TVmaze: {film}", lambda: src.tvmaze(re.sub(r"\s*\(.*?\)\s*$", "", film))))
    seen: set[str] = set()
    for label, call in steps:
        run.calls += 1
        try:
            got = call()
        except ProviderError as exc:
            if exc.kind == "transient" or exc.status in (403, 429):
                run.failed_queries.append(f"{label} ({exc.detail})")
                continue
            if exc.kind == "request":
                run.failed_queries.append(f"{label} ({exc.detail})")
                continue
            raise
        items = got if isinstance(got, list) else ([got] if got else [])
        added = 0
        for s in items:
            if not s.text or s.url in seen or not approved_domain(s.url):
                continue
            seen.add(s.url)
            run.sources.append(WebSource(f"S{len(run.sources) + 1}", label, s.url, s.title, s.description, s.text))
            added += 1
        if not added:
            run.empty_queries.append(label)
    return run
