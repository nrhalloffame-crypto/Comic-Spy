"""Gemini on Vertex AI (decision 0001): service-account auth and generateContent.

Auth follows Google's service-account flow: sign a short JWT with the key file's private key
(RS256), exchange it at the key's token_uri for a one-hour access token, and cache it. The key
file is mounted only into the render service and is never logged.

Images: generate_image sends reference images inline plus a prompt and returns one 9:16 image.

Video understanding: a public YouTube URL is passed as fileData; Google fetches the video, so
nothing is downloaded on our side. One YouTube URL per request.
"""
from __future__ import annotations

import base64
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.adapters.http import ProviderError, post_form, post_json

SCOPE = "https://www.googleapis.com/auth/cloud-platform"


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def signed_jwt(key: dict[str, Any], now: int | None = None) -> str:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    now = int(now if now is not None else time.time())
    header = {"alg": "RS256", "typ": "JWT", "kid": key.get("private_key_id", "")}
    claims = {"iss": key["client_email"], "scope": SCOPE, "aud": key["token_uri"], "iat": now, "exp": now + 3600}
    signing_input = f"{_b64url(json.dumps(header).encode())}.{_b64url(json.dumps(claims).encode())}"
    private = serialization.load_pem_private_key(key["private_key"].encode(), password=None)
    sig = private.sign(signing_input.encode(), padding.PKCS1v15(), hashes.SHA256())
    return f"{signing_input}.{_b64url(sig)}"


class ServiceAccountToken:
    def __init__(self, key_file: Path, *, timeout: float, transport=post_form, clock=time.time):
        try:
            self.key = json.loads(Path(key_file).read_text())
        except FileNotFoundError:
            raise ProviderError("vertex", "auth", "the Vertex key file is missing (VERTEX_KEY_FILE)") from None
        except json.JSONDecodeError:
            raise ProviderError("vertex", "auth", "the Vertex key file is not valid JSON") from None
        if self.key.get("type") != "service_account" or not self.key.get("private_key"):
            raise ProviderError("vertex", "auth", "VERTEX_KEY_FILE is not a service-account key "
                                                  "(the placeholder is mounted when no key is set)")
        self.timeout = timeout
        self._post = transport
        self._clock = clock
        self._token: str | None = None
        self._expires = 0.0

    def get(self) -> str:
        if self._token and self._clock() < self._expires - 60:
            return self._token
        resp = self._post("vertex", self.key["token_uri"], {
            "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
            "assertion": signed_jwt(self.key, int(self._clock()))}, self.timeout)
        self._token = resp.get("access_token")
        if not self._token:
            raise ProviderError("vertex", "auth", "token exchange returned no access token")
        self._expires = self._clock() + float(resp.get("expires_in", 3600))
        return self._token


@dataclass(frozen=True)
class GeminiResult:
    data: dict[str, Any]
    input_tokens: int
    output_tokens: int
    cost_usd: float
    model: str


def youtube_watch_url(url: str) -> str:
    """Shorts links -> the watch URL form Gemini's YouTube input expects."""
    m = re.search(r"(?:youtube\.com/(?:shorts/|watch\?v=)|youtu\.be/)([\w-]{6,})", url)
    if not m:
        raise ValueError(f"not a YouTube video URL: {url}")
    return f"https://www.youtube.com/watch?v={m.group(1)}"


class GeminiVertex:
    def __init__(self, token: ServiceAccountToken, *, project: str, location: str, timeout: float,
                 usd_per_mtok_in: float, usd_per_mtok_out: float, transport=post_json):
        if not project:
            raise ProviderError("vertex", "auth", "GOOGLE_CLOUD_PROJECT is not set")
        self.token = token
        self.project = project
        self.location = location
        self.timeout = timeout
        self.price_in = usd_per_mtok_in
        self.price_out = usd_per_mtok_out
        self._post = transport

    def endpoint(self, model: str) -> str:
        host = "aiplatform.googleapis.com" if self.location == "global" else f"{self.location}-aiplatform.googleapis.com"
        return (f"https://{host}/v1/projects/{self.project}/locations/{self.location}"
                f"/publishers/google/models/{model}:generateContent")

    def json_from_video(self, model: str, video_url: str, prompt: str, *, max_tokens: int = 8192) -> GeminiResult:
        payload = {
            "contents": [{"role": "user", "parts": [
                {"fileData": {"fileUri": youtube_watch_url(video_url), "mimeType": "video/mp4"}},
                {"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2,
                                 "maxOutputTokens": max_tokens},
        }
        resp = self._post("vertex", self.endpoint(model), payload,
                          {"authorization": f"Bearer {self.token.get()}"}, self.timeout)
        meta = resp.get("usageMetadata") or {}
        tin, tout = int(meta.get("promptTokenCount", 0)), int(meta.get("candidatesTokenCount", 0))
        tout += int(meta.get("thoughtsTokenCount", 0))
        cost = round((tin * self.price_in + tout * self.price_out) / 1_000_000, 6)
        cands = resp.get("candidates") or []
        if not cands:
            reason = (resp.get("promptFeedback") or {}).get("blockReason", "no candidates")
            raise ProviderError("vertex", "request", f"Gemini returned no answer ({reason})", cost=cost)
        cand = cands[0]
        if cand.get("finishReason") == "MAX_TOKENS":
            raise ProviderError("vertex", "request", "Gemini's answer was cut off at max tokens", cost=cost)
        text = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts", []))
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            raise ProviderError("vertex", "request", "Gemini's answer was not JSON", cost=cost) from None
        return GeminiResult(data, tin, tout, cost, model)

    def generate_image(self, model: str, prompt: str, references: list[tuple[bytes, str]], *,
                        prices: ImagePrices, aspect_ratio: str = "9:16", image_size: str = "1K") -> ImageResult:
        parts: list[dict[str, Any]] = [{"inlineData": {"mimeType": mime, "data": base64.b64encode(data).decode()}}
                                       for data, mime in references]
        parts.append({"text": prompt})
        payload = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"responseModalities": ["TEXT", "IMAGE"], "candidateCount": 1,
                                 "imageConfig": {"aspectRatio": aspect_ratio, "imageSize": image_size}},
        }
        resp = self._post("vertex", self.endpoint(model), payload,
                          {"authorization": f"Bearer {self.token.get()}"}, self.timeout)
        tin, tout, cost = image_cost(resp.get("usageMetadata") or {}, prices)
        cands = resp.get("candidates") or []
        if not cands:
            reason = (resp.get("promptFeedback") or {}).get("blockReason", "no candidates")
            raise ProviderError("vertex", "request", f"Gemini returned no image ({reason})", cost=cost)
        cand = cands[0]
        content_parts = (cand.get("content") or {}).get("parts", [])
        images = [p["inlineData"] for p in content_parts if (p.get("inlineData") or {}).get("data")]
        note = " ".join(p.get("text", "") for p in content_parts if p.get("text") and not p.get("thought")).strip()
        if not images:
            why = cand.get("finishReason", "no image part")
            raise ProviderError("vertex", "request", f"Gemini returned no image ({why})"
                                + (f": {note[:200]}" if note else ""), cost=cost)
        img = images[-1]
        if not tout:  # no usage reported: charge the documented token count for one image of this size
            tout = IMAGE_TOKENS.get(image_size, max(IMAGE_TOKENS.values()))
            cost = round(cost + tout * prices.output_image / 1_000_000, 6)
        return ImageResult(base64.b64decode(img["data"]), img.get("mimeType", "image/png"), tin, tout, cost, model, note)


# --- image generation (decision 0001: Gemini 3.1 Flash Image on Vertex AI) --------------------------

# Output tokens per generated image by size (Vertex AI model card); input images cost 1120 tokens each.
IMAGE_TOKENS = {"512": 747, "1K": 1120, "2K": 1680, "4K": 2520}


@dataclass(frozen=True)
class ImagePrices:
    """USD per million tokens. Output image tokens are billed far above text (1K image = 1120 tokens)."""
    input: float
    output_text: float
    output_image: float


@dataclass(frozen=True)
class ImageResult:
    image: bytes
    mime_type: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    model: str
    note: str  # any text the model returned alongside the image


def image_cost(meta: dict[str, Any], prices: ImagePrices) -> tuple[int, int, float]:
    """(input tokens, output tokens, USD). Output tokens without a modality breakdown are charged at the
    image rate, so the estimate errs high and the spend guard trips early rather than late."""
    tin = int(meta.get("promptTokenCount", 0))
    tout = int(meta.get("candidatesTokenCount", 0)) + int(meta.get("thoughtsTokenCount", 0))
    details = meta.get("candidatesTokensDetails") or []
    image_tokens = sum(int(d.get("tokenCount", 0)) for d in details if d.get("modality") == "IMAGE")
    if details:
        text_tokens = max(tout - image_tokens, 0)
    else:
        image_tokens, text_tokens = tout, 0
    cost = (tin * prices.input + text_tokens * prices.output_text + image_tokens * prices.output_image) / 1_000_000
    return tin, tout, round(cost, 6)
