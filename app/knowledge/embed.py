"""Text embeddings for meaning search.

VertexEmbedder calls Vertex AI's text embeddings API (``:predict`` on gemini-embedding-001) with the
render service's key, one text per request, cut to DIMS numbers per text. Passages are embedded as
RETRIEVAL_DOCUMENT and searches as RETRIEVAL_QUERY. HashEmbedder is a deterministic stand-in for tests
and fixture runs: texts that share words get similar vectors, with no network and no cost.
"""
from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass
from typing import Protocol

from app.adapters.http import ProviderError, post_json

DIMS = 768


class Embedder(Protocol):
    model: str
    cost_usd: float

    def embed(self, text: str, *, query: bool) -> list[float]: ...


@dataclass
class VertexEmbedder:
    token: object                 # app.adapters.vertex.ServiceAccountToken
    project: str
    location: str
    model: str
    usd_per_mtok: float
    timeout: float = 60.0
    transport: object = post_json
    cost_usd: float = 0.0
    calls: int = 0

    def endpoint(self) -> str:
        host = "aiplatform.googleapis.com" if self.location == "global" else f"{self.location}-aiplatform.googleapis.com"
        return (f"https://{host}/v1/projects/{self.project}/locations/{self.location}"
                f"/publishers/google/models/{self.model}:predict")

    def embed(self, text: str, *, query: bool) -> list[float]:
        if not self.project:
            raise ProviderError("vertex", "auth", "GOOGLE_CLOUD_PROJECT is not set")
        payload = {"instances": [{"content": text[:8000],
                                  "task_type": "RETRIEVAL_QUERY" if query else "RETRIEVAL_DOCUMENT"}],
                   "parameters": {"outputDimensionality": DIMS, "autoTruncate": True}}
        resp = self.transport("vertex", self.endpoint(), payload,
                              {"authorization": f"Bearer {self.token.get()}"}, self.timeout)
        self.calls += 1
        preds = resp.get("predictions") or []
        emb = (preds[0].get("embeddings") or {}) if preds else {}
        values = emb.get("values") or []
        tokens = int((emb.get("statistics") or {}).get("token_count", len(text) / 4))
        self.cost_usd += tokens * self.usd_per_mtok / 1_000_000
        if len(values) != DIMS:
            raise ProviderError("vertex", "request", f"embedding has {len(values)} numbers, expected {DIMS}")
        return normalize([float(v) for v in values])


class HashEmbedder:
    """Bag-of-words hashed into DIMS buckets (tests and fixture runs only)."""
    model = "hash-768"

    def __init__(self) -> None:
        self.cost_usd = 0.0
        self.calls = 0

    def embed(self, text: str, *, query: bool) -> list[float]:
        self.calls += 1
        v = [0.0] * DIMS
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            word = word[:-1] if len(word) > 4 and word.endswith("s") else word   # crude plural folding
            h = int(hashlib.sha256(word.encode()).hexdigest()[:8], 16)
            v[h % DIMS] += 1.0
        return normalize(v)


def normalize(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def to_pg(v: list[float]) -> str:
    """pgvector text form: '[0.1,0.2,...]'."""
    return "[" + ",".join(f"{x:.6f}" for x in v) + "]"


def vertex_embedder(settings) -> VertexEmbedder:
    from app.adapters.vertex import ServiceAccountToken

    if not settings.vertex_key_file:
        raise ProviderError("vertex", "auth", "VERTEX_KEY_FILE is not set; run knowledge sync in the render service")
    return VertexEmbedder(ServiceAccountToken(settings.vertex_key_file, timeout=60),
                          project=settings.google_cloud_project or "", location=settings.embed_location,
                          model=settings.embed_model, usd_per_mtok=settings.embed_usd_per_mtok,
                          timeout=settings.provider_timeout_seconds)
