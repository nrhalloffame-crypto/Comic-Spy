"""Language-model provider adapter: Claude through the Anthropic Messages API.

One call shape for the agents: a system prompt, a user message and a JSON schema the model must
fill (a forced tool call), returning the parsed object plus token usage and estimated cost.
"""
from __future__ import annotations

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

    def structured(self, *, system: str, user: str, tool_name: str, tool_description: str,
                   schema: dict[str, Any], max_tokens: int = 8000) -> StructuredResult:
        payload = {
            "model": self.model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
            "tools": [{"name": tool_name, "description": tool_description, "input_schema": schema}],
            "tool_choice": {"type": "tool", "name": tool_name},
        }
        resp = self._post("anthropic", self.url, payload,
                          {"x-api-key": self._key, "anthropic-version": API_VERSION}, self.timeout)
        usage = resp.get("usage") or {}
        tin, tout = int(usage.get("input_tokens", 0)), int(usage.get("output_tokens", 0))
        cost = (tin * self.price_in + tout * self.price_out) / 1_000_000
        blocks = [b for b in resp.get("content", []) if b.get("type") == "tool_use" and b.get("name") == tool_name]
        if not blocks:
            raise ProviderError("anthropic", "request", f"no {tool_name} result (stop_reason={resp.get('stop_reason')})")
        if resp.get("stop_reason") == "max_tokens":
            raise ProviderError("anthropic", "request", "structured output was cut off at max_tokens")
        return StructuredResult(blocks[0].get("input") or {}, Usage(tin, tout, round(cost, 6)),
                                resp.get("model", self.model), resp.get("stop_reason"))
