"""Kristen's voice without network: the Gemini-TTS request, audio handling, costs and the sample script."""
import base64

import pytest

from app.adapters.http import ProviderError
from app.adapters.vertex import GeminiVertex, SpeechPrices, legacy_tts, pcm_to_wav, wav_seconds
from app.control.voice import DEFAULT_TEXT, DEFAULT_VOICES, KNOWN_VOICES, KRISTEN_STYLE, estimate_cost

PRICES = SpeechPrices(1.0, 20.0)
PCM_1S = b"\x00\x00" * 24000  # one second of 24 kHz mono 16-bit silence


class Tok:
    def get(self):
        return "tok"


def _client(responses, sent):
    def post(provider, url, payload, headers, timeout):
        sent.append(payload)
        r = responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r
    return GeminiVertex(Tok(), project="p", location="global", timeout=30, usd_per_mtok_in=0.3, usd_per_mtok_out=2.5,
                        transport=post)


def _audio(data, mime, meta=None):
    return {"candidates": [{"content": {"parts": [{"inlineData": {"mimeType": mime,
                                                                  "data": base64.b64encode(data).decode()}}]}}],
            "usageMetadata": meta if meta is not None else {"promptTokenCount": 40, "candidatesTokenCount": 25}}


def test_38_sends_style_separately_and_keeps_wav():
    sent = []
    wav = pcm_to_wav(PCM_1S)
    res = _client([_audio(wav, "audio/wav")], sent).speak("gemini-3.8-flash-tts", "Hello there.", "Sulafat",
                                                          KRISTEN_STYLE, prices=PRICES)
    part = sent[0]["contents"][0]["parts"][0]
    assert part["text"] == "Hello there." and part["speechMetadata"] == {"style": KRISTEN_STYLE}
    cfg = sent[0]["generationConfig"]
    assert cfg["responseModalities"] == ["AUDIO"]
    assert cfg["speechConfig"]["voiceConfig"]["prebuiltVoiceConfig"]["voiceName"] == "Sulafat"
    assert res.wav == wav and res.seconds == pytest.approx(1.0) and res.style_sent
    assert res.cost_usd == pytest.approx((40 * 1.0 + 25 * 20.0) / 1e6)


def test_older_models_take_style_in_the_prompt_and_return_pcm():
    sent = []
    res = _client([_audio(PCM_1S, "audio/L16;codec=pcm;rate=24000")], sent).speak(
        "gemini-3.1-flash-tts-preview", "Hello.", "Kore", "Warmly", prices=PRICES)
    part = sent[0]["contents"][0]["parts"][0]
    assert part == {"text": "Warmly: Hello."}
    assert res.wav[:4] == b"RIFF" and wav_seconds(res.wav) == pytest.approx(1.0)
    assert legacy_tts("gemini-2.5-flash-tts") and not legacy_tts("gemini-3.8-flash-lite-tts")


def test_rejected_style_field_retries_without_it():
    sent = []
    bad = ProviderError("vertex", "request", "Invalid JSON payload: Unknown name speechMetadata", status=400)
    res = _client([bad, _audio(pcm_to_wav(PCM_1S), "audio/wav")], sent).speak(
        "gemini-3.8-flash-tts", "Hi.", "Leda", "Warm", prices=PRICES)
    assert "speechMetadata" not in sent[1]["contents"][0]["parts"][0] and not res.style_sent


def test_no_usage_charges_by_duration_and_no_audio_is_an_error():
    res = _client([_audio(pcm_to_wav(PCM_1S * 2), "audio/wav", meta={})], []).speak(
        "gemini-3.8-flash-tts", "Hi.", "Leda", "", prices=PRICES)
    assert res.output_tokens == 51 and res.cost_usd == pytest.approx(51 * 20.0 / 1e6)
    with pytest.raises(ProviderError, match="no audio"):
        _client([{"candidates": [{"finishReason": "OTHER", "content": {"parts": []}}]}], []).speak(
            "gemini-3.8-flash-tts", "Hi.", "Leda", "", prices=PRICES)


def test_defaults_are_known_voices_and_estimates_err_high():
    assert set(DEFAULT_VOICES) <= set(KNOWN_VOICES)
    words = len(DEFAULT_TEXT.split())
    real = (words * 1.3 * 1.0 + words / 2.8 * 25 * 20.0) / 1e6
    assert estimate_cost(PRICES, DEFAULT_TEXT) > real
