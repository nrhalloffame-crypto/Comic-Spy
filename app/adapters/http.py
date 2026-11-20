"""Minimal JSON-over-HTTPS client on the standard library (no extra runtime dependency).

Errors are sorted the way the queue needs them:
  transient  timeouts, connection failures, 408/409/429, 5xx and overload: retry with backoff
  quota      the provider's prepaid or monthly credit is used up: a person decides
  auth       the key was rejected: a person fixes the key
  request    the request itself was refused: a bug or a changed API, not worth retrying
Keys are sent in headers only and never appear in error text.
"""
from __future__ import annotations

import json
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any


@dataclass
class ProviderError(Exception):
    provider: str
    kind: str          # transient | quota | auth | request
    detail: str
    status: int | None = None
    cost: float = 0.0     # spend already incurred (e.g. a reply that came back unusable)

    def __str__(self) -> str:
        code = f" HTTP {self.status}" if self.status else ""
        return f"{self.provider}{code} ({self.kind}): {self.detail}"


QUOTA_HINTS = ("credit balance", "insufficient credit", "payment required", "billing", "quota exceeded",
               "out of credits", "insufficient_quota")


def post_json(provider: str, url: str, payload: dict, headers: dict[str, str], timeout: float) -> dict[str, Any]:
    body = json.dumps(payload).encode()
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"content-type": "application/json", "accept": "application/json",
                                          "user-agent": "comic-spy/0.1", **headers})
    return _send(provider, req, timeout)


def post_form(provider: str, url: str, form: dict[str, str], timeout: float) -> dict[str, Any]:
    """POST application/x-www-form-urlencoded (OAuth token exchange)."""
    import urllib.parse

    req = urllib.request.Request(url, data=urllib.parse.urlencode(form).encode(), method="POST",
                                 headers={"content-type": "application/x-www-form-urlencoded",
                                          "accept": "application/json", "user-agent": "comic-spy/0.1"})
    return _send(provider, req, timeout)


def get_json(provider: str, url: str, headers: dict[str, str], timeout: float, *,
             not_found_ok: bool = False) -> Any:
    """GET a JSON document. With not_found_ok, a 404 returns None instead of raising."""
    req = urllib.request.Request(url, method="GET", headers={"accept": "application/json", **headers})
    try:
        return _send(provider, req, timeout)
    except ProviderError as exc:
        if not_found_ok and exc.status == 404:
            return None
        raise


def _send(provider: str, req: urllib.request.Request, timeout: float) -> Any:
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        text = _error_text(exc)
        status = exc.code
        low = text.lower()
        if status in (401, 403):
            raise ProviderError(provider, "auth", "key rejected; check the key in .env", status) from None
        if status == 402 or any(h in low for h in QUOTA_HINTS):
            raise ProviderError(provider, "quota", text, status) from None
        if status in (408, 409, 425, 429) or status >= 500:
            raise ProviderError(provider, "transient", text, status) from None
        raise ProviderError(provider, "request", text, status) from None
    except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as exc:
        reason = getattr(exc, "reason", exc)
        raise ProviderError(provider, "transient", f"network: {reason}") from None
    except json.JSONDecodeError:
        raise ProviderError(provider, "transient", "response was not JSON") from None


def _error_text(exc: urllib.error.HTTPError) -> str:
    try:
        raw = exc.read().decode("utf-8", "replace")
    except Exception:  # noqa: BLE001 - best effort only
        return exc.reason or "error"
    try:
        data = json.loads(raw)
        err = data.get("error", data)
        if isinstance(err, dict):
            return str(err.get("message") or err.get("type") or err)[:300]
        return str(err)[:300]
    except json.JSONDecodeError:
        return raw[:300]
