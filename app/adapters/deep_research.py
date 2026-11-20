"""Web research adapter: Firecrawl search with page content (API v2).

Follows the deep-research pattern in the AI Production Workflow (search, read pages, keep every
finding attached to its source) in Python rather than the pinned Node wrapper; see decision 0001.
Each result keeps its URL, title and page text, so a finding can be checked against the exact
text it came from. Failed searches are reported separately from searches that found nothing.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.adapters.http import ProviderError, post_json

API_URL = "https://api.firecrawl.dev/v2/search"


@dataclass(frozen=True)
class WebSource:
    source_id: str          # S1, S2, ... stable within one research run
    query: str
    url: str
    title: str
    description: str
    text: str               # page markdown, trimmed to the configured length


@dataclass
class SearchRun:
    sources: list[WebSource] = field(default_factory=list)
    empty_queries: list[str] = field(default_factory=list)     # searched fine, nothing useful came back
    failed_queries: list[str] = field(default_factory=list)    # the search itself failed (kept separate)
    calls: int = 0


class FirecrawlClient:
    def __init__(self, api_key: str, *, timeout: float, url: str = API_URL, transport=post_json):
        if not api_key:
            raise ProviderError("firecrawl", "auth", "FIRECRAWL_API_KEY is not set")
        self._key = api_key
        self.timeout = timeout
        self.url = url
        self._post = transport

    def search(self, query: str, limit: int) -> list[dict]:
        payload = {"query": query, "limit": limit, "timeout": int(self.timeout * 1000),
                   "scrapeOptions": {"formats": ["markdown"], "onlyMainContent": True}}
        resp = self._post("firecrawl", self.url, payload, {"authorization": f"Bearer {self._key}"},
                          self.timeout + 15)
        if resp.get("success") is False:
            raise ProviderError("firecrawl", "request", str(resp.get("error") or "search failed")[:300])
        data = resp.get("data") or []
        if isinstance(data, dict):  # v2 groups results by source type
            data = data.get("web") or []
        return [d for d in data if isinstance(d, dict) and d.get("url")]


def gather(client: FirecrawlClient, queries: list[str], *, per_query: int, max_chars: int) -> SearchRun:
    """Run each query once; dedupe by URL; keep transient failures as failed searches."""
    run = SearchRun()
    seen: set[str] = set()
    for q in queries:
        run.calls += 1
        try:
            results = client.search(q, per_query)
        except ProviderError as exc:
            if exc.kind != "transient":
                raise
            run.failed_queries.append(f"{q} ({exc.detail})")
            continue
        added = 0
        for r in results:
            url = r["url"].split("#")[0]
            if url in seen:
                continue
            seen.add(url)
            meta = r.get("metadata") or {}
            text = (r.get("markdown") or "").strip()
            if not text and not r.get("description"):
                continue
            run.sources.append(WebSource(
                source_id=f"S{len(run.sources) + 1}", query=q, url=url,
                title=str(r.get("title") or meta.get("title") or "")[:200],
                description=str(r.get("description") or meta.get("description") or "")[:500],
                text=text[:max_chars]))
            added += 1
        if added == 0:
            run.empty_queries.append(q)
    return run
