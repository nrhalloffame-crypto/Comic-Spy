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

    def json_from_video(self, model: str, video_url: str, prompt: str, *, max_tokens: int = 8192,
                        fps: float | None = None) -> GeminiResult:
        """fps: frames per second Gemini samples (default 1); higher sees fast cuts and animation timing."""
        part: dict[str, Any] = {"fileData": {"fileUri": youtube_watch_url(video_url), "mimeType": "video/mp4"}}
        if fps:
            part["videoMetadata"] = {"fps": fps}
        return self._json(model, [part, {"text": prompt}], max_tokens)

    def json_from_image(self, model: str, image: bytes, mime: str, prompt: str, *,
                        max_tokens: int = 4096) -> GeminiResult:
        return self._json(model, [{"inlineData": {"mimeType": mime, "data": base64.b64encode(image).decode()}},
                                  {"text": prompt}], max_tokens)

    def json_from_media(self, model: str, data: bytes, mime: str, prompt: str, *,
                        max_tokens: int = 8192) -> GeminiResult:
        """Inline media (an image, or a short video under ~15 MB such as a final cut) plus a prompt."""
        return self.json_from_image(model, data, mime, prompt, max_tokens=max_tokens)

    def _json(self, model: str, parts: list[dict[str, Any]], max_tokens: int) -> GeminiResult:
        payload = {
            "contents": [{"role": "user", "parts": parts}],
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

    def speak(self, model: str, text: str, voice: str, style: str, *, prices: SpeechPrices) -> SpeechResult:
        """One voice reading `text`. Gemini 3.8 TTS takes the delivery style in speechMetadata (style words in
        the text may be read aloud); older models take it as a prompt prefix. If Vertex rejects the
        speechMetadata field, retry once without it so a schema mismatch costs nothing but a 400."""
        voice_cfg = {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}
        config = {"responseModalities": ["AUDIO"], "speechConfig": voice_cfg}
        legacy = legacy_tts(model)
        part: dict[str, Any] = {"text": f"{style.strip()}: {text}" if legacy and style.strip() else text}
        if not legacy and style.strip():
            part["speechMetadata"] = {"style": style.strip()}
        headers = {"authorization": f"Bearer {self.token.get()}"}
        payload = {"contents": [{"role": "user", "parts": [part]}], "generationConfig": config}
        style_sent = bool(style.strip())
        try:
            resp = self._post("vertex", self.endpoint(model), payload, headers, self.timeout)
        except ProviderError as exc:
            if not ("speechMetadata" in part and exc.status == 400):
                raise
            part.pop("speechMetadata")
            style_sent = False
            resp = self._post("vertex", self.endpoint(model), payload, headers, self.timeout)
        meta = resp.get("usageMetadata") or {}
        tin = int(meta.get("promptTokenCount", 0))
        tout = int(meta.get("candidatesTokenCount", 0))
        cands = resp.get("candidates") or []
        parts = ((cands[0].get("content") or {}).get("parts", [])) if cands else []
        audio = [p["inlineData"] for p in parts if (p.get("inlineData") or {}).get("data")]
        cost = round((tin * prices.input + tout * prices.output_audio) / 1_000_000, 6)
        if not audio:
            why = (cands[0].get("finishReason") if cands else None) or \
                (resp.get("promptFeedback") or {}).get("blockReason", "no audio part")
            raise ProviderError("vertex", "request", f"Gemini returned no audio ({why})", cost=cost)
        wav = _audio_to_wav(base64.b64decode(audio[0]["data"]), audio[0].get("mimeType", ""))
        seconds = wav_seconds(wav)
        if not tout:  # no usage reported: charge the documented rate for the audio we got
            tout = int(seconds * AUDIO_TOKENS_PER_SECOND) + 1
            cost = round((tin * prices.input + tout * prices.output_audio) / 1_000_000, 6)
        return SpeechResult(wav, round(seconds, 3), tin, tout, cost, model, style_sent)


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


# --- speech (decision 0001 as updated 2026-11-21: Gemini-TTS on Vertex AI) ---------------------------

AUDIO_TOKENS_PER_SECOND = 25


@dataclass(frozen=True)
class SpeechPrices:
    """USD per million tokens: text in, audio out (25 audio tokens per second)."""
    input: float
    output_audio: float


@dataclass(frozen=True)
class SpeechResult:
    wav: bytes
    seconds: float
    input_tokens: int
    output_tokens: int
    cost_usd: float
    model: str
    style_sent: bool  # False when the model rejected the separate style field and spoke without it


def legacy_tts(model: str) -> bool:
    """Gemini TTS models before 3.8 take delivery directions in the prompt and return raw PCM."""
    return not re.match(r"gemini-(\d+)\.(\d+)", model) or tuple(
        int(x) for x in re.match(r"gemini-(\d+)\.(\d+)", model).groups()) < (3, 8)


def pcm_to_wav(pcm: bytes, rate: int = 24000, channels: int = 1, width: int = 2) -> bytes:
    import io
    import wave

    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def wav_seconds(wav: bytes) -> float:
    import io
    import wave

    with wave.open(io.BytesIO(wav), "rb") as w:
        return w.getnframes() / float(w.getframerate())


def _audio_to_wav(data: bytes, mime: str) -> bytes:
    m = mime.lower()
    if data[:4] == b"RIFF" or "wav" in m:
        return data
    if "l16" in m or "pcm" in m:
        rate = re.search(r"rate=(\d+)", m)
        return pcm_to_wav(data, int(rate.group(1)) if rate else 24000)
    raise ProviderError("vertex", "request", f"Gemini returned audio as {mime}, which Comic Spy can't use")


# --- animated panels (owner's test of option B, 2026-11-21: Veo image-to-video) -----------------------

@dataclass(frozen=True)
class ClipResult:
    video: bytes
    mime_type: str
    seconds: int
    cost_usd: float
    model: str


def veo_base(project: str, location: str, model: str) -> str:
    host = "aiplatform.googleapis.com" if location == "global" else f"{location}-aiplatform.googleapis.com"
    return f"https://{host}/v1/projects/{project}/locations/{location}/publishers/google/models/{model}"


MAX_REFERENCES = 3
REFERENCE_SECONDS = 8


def veo_payload(*, image: bytes, mime: str, prompt: str, seconds: int, resolution: str,
                references: list[tuple[bytes, str]] | None = None) -> dict:
    """Image-to-video: `image` is the clip's first frame. Reference-to-video ("ingredients", owner's choice
    2026-11-22): `image` and `references` are all asset images (the scene and the characters to keep looking
    the same); Veo makes a new shot from them. Veo can't combine the two, and reference clips are 8 seconds."""
    def enc(data: bytes, m: str) -> dict:
        return {"bytesBase64Encoded": base64.b64encode(data).decode(), "mimeType": m}

    params = {"aspectRatio": "9:16", "durationSeconds": seconds, "sampleCount": 1, "generateAudio": False,
              "resolution": resolution, "personGeneration": "allow_adult"}
    if references is None:
        return {"instances": [{"prompt": prompt, "image": enc(image, mime)}],
                "parameters": {**params, "resizeMode": "crop"}}
    assets = [(image, mime), *references]
    if len(assets) > MAX_REFERENCES:
        raise ValueError(f"Veo takes at most {MAX_REFERENCES} reference images; got {len(assets)}")
    if seconds != REFERENCE_SECONDS:
        raise ValueError(f"Veo reference-to-video clips are {REFERENCE_SECONDS} seconds")
    return {"instances": [{"prompt": prompt, "referenceImages": [{"image": enc(d, m), "referenceType": "asset"}
                                                                for d, m in assets]}],
            "parameters": params}


def animate_image(post, token, *, project: str, location: str, model: str, image: bytes, mime: str, prompt: str,
                  seconds: int, usd_per_second: float, resolution: str = "720p", timeout: float = 60,
                  poll_every: float = 10, max_wait: float = 900, sleep=time.sleep,
                  references: list[tuple[bytes, str]] | None = None) -> ClipResult:
    """Start a Veo long-running job for one image, poll it, and return the clip bytes (no Cloud Storage: the
    video comes back inline). Billed per generated second; a clip the safety filter removes still counts.
    With `references`, the image and the references guide a new shot instead (see veo_payload)."""
    base = veo_base(project, location, model)
    headers = {"authorization": f"Bearer {token.get()}"}
    payload = veo_payload(image=image, mime=mime, prompt=prompt, seconds=seconds, resolution=resolution,
                          references=references)
    op = post("vertex", f"{base}:predictLongRunning", payload, headers, timeout)
    name = op.get("name")
    if not name:
        raise ProviderError("vertex", "request", f"Veo didn't start a job: {str(op)[:200]}")
    cost = round(seconds * usd_per_second, 6)
    waited = 0.0
    while True:
        sleep(poll_every)
        waited += poll_every
        res = post("vertex", f"{base}:fetchPredictOperation", {"operationName": name},
                   {"authorization": f"Bearer {token.get()}"}, timeout)
        if res.get("done"):
            break
        if waited >= max_wait:
            raise ProviderError("vertex", "transient", f"Veo job still running after {int(max_wait)}s", cost=cost)
    if res.get("error"):
        raise ProviderError("vertex", "request", f"Veo failed: {res['error'].get('message', res['error'])}",
                            cost=cost)
    body = res.get("response") or {}
    videos = body.get("videos") or body.get("generatedSamples") or []
    inline = [v for v in videos if v.get("bytesBase64Encoded") or (v.get("video") or {}).get("bytesBase64Encoded")]
    if not inline:
        reasons = body.get("raiMediaFilteredReasons") or []
        why = "; ".join(reasons) if reasons else ("filtered by Google's safety filter"
                                                   if body.get("raiMediaFilteredCount") else "no video returned")
        raise ProviderError("vertex", "request", f"Veo returned no clip ({why})", cost=cost)
    v = inline[0]
    data = v.get("bytesBase64Encoded") or v["video"]["bytesBase64Encoded"]
    return ClipResult(base64.b64decode(data), v.get("mimeType") or "video/mp4", seconds, cost, model)
