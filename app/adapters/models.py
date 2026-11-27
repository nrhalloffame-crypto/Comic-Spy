"""Language-model provider adapter: Claude through the Anthropic Messages API.

One call shape for the agents: a system prompt, a user message and a JSON schema the reply must
follow (structured outputs, `output_config.format`), returning the parsed object plus token
usage and estimated cost. Forced tool use isn't used: current models reject it.
"""
from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from typing import Any

from app.adapters.http import ProviderError, post_json

API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2023-06-01"


@dataclass(frozen=True)
class Usage:
    input_tokens: int
    output_tokens: int
    cost_usd: float


@dataclass(frozen=True)
class StructuredResult:
    data: dict[str, Any]
    usage: Usage
    model: str
    stop_reason: str | None


def strict_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Fit a schema to the structured-outputs subset: closed objects, anyOf for nullable types,
    no maxItems, minItems 0 or 1."""
    s = copy.deepcopy(schema)

    def walk(node):
        if isinstance(node, dict):
            if isinstance(node.get("type"), list):  # ["string", "null"] -> anyOf
                node["anyOf"] = [{"type": t} for t in node.pop("type")]
            if node.get("type") == "object" or "properties" in node:
                node["additionalProperties"] = False
            node.pop("maxItems", None)
            if node.get("minItems", 0) > 1:
                node["minItems"] = 1
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(s)
    return s


class ClaudeClient:
    def __init__(self, api_key: str, model: str, *, timeout: float, usd_per_mtok_in: float,
                 usd_per_mtok_out: float, url: str = API_URL, transport=post_json):
        if not api_key:
            raise ProviderError("anthropic", "auth", "ANTHROPIC_API_KEY is not set")
        self._key = api_key
        self.model = model
        self.timeout = timeout
        self.price_in = usd_per_mtok_in
        self.price_out = usd_per_mtok_out
        self.url = url
        self._post = transport

    def structured(self, *, system: str, user: str, schema: dict[str, Any],
                   max_tokens: int = 8000) -> StructuredResult:
        payload = {
            "model": self.model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
            "output_config": {"format": {"type": "json_schema", "schema": strict_schema(schema)}},
        }
        resp = self._post("anthropic", self.url, payload,
                          {"x-api-key": self._key, "anthropic-version": API_VERSION}, self.timeout)
        usage = resp.get("usage") or {}
        tin, tout = int(usage.get("input_tokens", 0)), int(usage.get("output_tokens", 0))
        cost = round((tin * self.price_in + tout * self.price_out) / 1_000_000, 6)
        stop = resp.get("stop_reason")
        if stop == "max_tokens":
            raise ProviderError("anthropic", "request", "structured output was cut off at max_tokens", cost=cost)
        if stop == "refusal":
            raise ProviderError("anthropic", "request", "the model declined to answer", cost=cost)
        text = "".join(b.get("text", "") for b in resp.get("content", []) if b.get("type") == "text").strip()
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            raise ProviderError("anthropic", "request", f"reply was not JSON (stop_reason={stop})", cost=cost) from None
        if not isinstance(data, dict):
            raise ProviderError("anthropic", "request", "reply was not a JSON object", cost=cost)
        return StructuredResult(data, Usage(tin, tout, cost), resp.get("model", self.model), stop)

    def chat(self, *, system: str, messages: list[dict[str, str]], max_tokens: int = 2000) -> "ChatResult":
        """Plain-text conversation (the station's Claude chat): no tools, so it can only read and advise."""
        payload = {"model": self.model, "max_tokens": max_tokens, "system": system,
                   "messages": [{"role": m["role"], "content": m["content"]} for m in messages]}
        resp = self._post("anthropic", self.url, payload,
                          {"x-api-key": self._key, "anthropic-version": API_VERSION}, self.timeout)
        usage = resp.get("usage") or {}
        tin, tout = int(usage.get("input_tokens", 0)), int(usage.get("output_tokens", 0))
        cost = round((tin * self.price_in + tout * self.price_out) / 1_000_000, 6)
        text = "".join(b.get("text", "") for b in resp.get("content", []) if b.get("type") == "text").strip()
        if resp.get("stop_reason") == "refusal" or not text:
            raise ProviderError("anthropic", "request", "Claude didn't return an answer", cost=cost)
        if resp.get("stop_reason") == "max_tokens":
            text += "\n\n(The answer was cut off at its length limit; ask me to continue.)"
        return ChatResult(text, Usage(tin, tout, cost), resp.get("model", self.model))


@dataclass(frozen=True)
class ChatResult:
    text: str
    usage: Usage
    model: str
