"""Panel illustrations without network: the Vertex image request, cost estimates and the panel prompt."""
import base64

import pytest

from app.adapters.http import ProviderError
from app.adapters.vertex import GeminiVertex, ImagePrices, image_cost
from app.contracts.handoffs import Storyboard
from app.control.images import PURPOSES, estimate_cost, panel_prompt

PRICES = ImagePrices(0.50, 3.0, 60.0)


class Tok:
    def get(self):
        return "tok"


def _client(responses, sent):
    def post(provider, url, payload, headers, timeout):
        sent.append((url, payload, headers))
        return responses.pop(0)
    return GeminiVertex(Tok(), project="comic-spy-515317", location="global", timeout=30, usd_per_mtok_in=0.3,
                        usd_per_mtok_out=2.5, transport=post)


PNG = b"\x89PNG\r\n\x1a\nimage-bytes"


def _ok(meta=None, mime="image/png"):
    return {"candidates": [{"finishReason": "STOP", "content": {"parts": [
        {"text": "Here is the panel."}, {"inlineData": {"mimeType": mime, "data": base64.b64encode(PNG).decode()}}]}}],
        "usageMetadata": meta if meta is not None else {
            "promptTokenCount": 3500, "candidatesTokenCount": 1140,
            "candidatesTokensDetails": [{"modality": "IMAGE", "tokenCount": 1120}, {"modality": "TEXT", "tokenCount": 20}]}}


def test_image_request_shape_and_cost():
    sent = []
    g = _client([_ok()], sent)
    res = g.generate_image("gemini-3.1-flash-image", "draw P2", [(b"ref1", "image/png"), (b"ref2", "image/png")],
                           prices=PRICES, aspect_ratio="9:16", image_size="1K")
    url, payload, headers = sent[0]
    assert url == ("https://aiplatform.googleapis.com/v1/projects/comic-spy-515317/locations/global"
                   "/publishers/google/models/gemini-3.1-flash-image:generateContent")
    assert headers["authorization"] == "Bearer tok"
    parts = payload["contents"][0]["parts"]
    assert [p.get("inlineData", {}).get("data") for p in parts[:2]] == [base64.b64encode(b"ref1").decode(),
                                                                         base64.b64encode(b"ref2").decode()]
    assert parts[-1] == {"text": "draw P2"}
    cfg = payload["generationConfig"]
    assert cfg["responseModalities"] == ["TEXT", "IMAGE"] and cfg["imageConfig"] == {"aspectRatio": "9:16",
                                                                                        "imageSize": "1K"}
    assert res.image == PNG and res.mime_type == "image/png" and res.note == "Here is the panel."
    # 3500 in at $0.50, 20 text out at $3, 1120 image out at $60
    assert res.cost_usd == pytest.approx((3500 * 0.5 + 20 * 3 + 1120 * 60) / 1e6)


def test_cost_without_breakdown_is_charged_at_the_image_rate():
    assert image_cost({"promptTokenCount": 100, "candidatesTokenCount": 1200}, PRICES)[2] == pytest.approx(
        (100 * 0.5 + 1200 * 60) / 1e6)


def test_missing_usage_still_records_one_image():
    res = _client([_ok(meta={})], []).generate_image("m", "p", [], prices=PRICES, image_size="1K")
    assert res.cost_usd == pytest.approx(1120 * 60 / 1e6)


def test_no_image_is_a_request_error_with_the_cost():
    blocked = {"candidates": [{"finishReason": "IMAGE_SAFETY", "content": {"parts": [{"text": "I can't draw that."}]}}],
               "usageMetadata": {"promptTokenCount": 2000, "candidatesTokenCount": 10}}
    with pytest.raises(ProviderError) as exc:
        _client([blocked], []).generate_image("m", "p", [], prices=PRICES)
    assert exc.value.kind == "request" and "IMAGE_SAFETY" in str(exc.value) and "can't draw" in str(exc.value)
    assert exc.value.cost > 0
    with pytest.raises(ProviderError, match="SAFETY"):
        _client([{"promptFeedback": {"blockReason": "SAFETY"}}], []).generate_image("m", "p", [], prices=PRICES)


def test_estimate_errs_high():
    est = estimate_cost(PRICES, "1K")
    assert 0.068 < est < 0.075


def _storyboard():
    from app.workers.fixtures import storyboard
    return storyboard("CS-001", 1, "Spider-Man", 1, "v1.11")


def test_panel_prompt_rules_and_kristen():
    sb = _storyboard()
    assert isinstance(sb, Storyboard)
    for panel in sb.panels:
        prompt = panel_prompt(sb, panel, ["freeze on the dodge"], ["make Peter mid-dodge"])
        assert f"panel {panel.panel_id} of 5" in prompt and PURPOSES[panel.purpose] in prompt
        assert panel.illustration_direction in prompt and "freeze on the dodge" in prompt
        assert "No text of any kind" in prompt and "real actor's likeness" in prompt
        assert "rejected by the editor" in prompt and "mid-dodge" in prompt
        if panel.kristen_pose:
            assert "Keep her design exactly" in prompt
        else:
            assert "Kristen does not appear" in prompt
    plain = panel_prompt(sb, sb.panels[1], [], [])
    assert "Edit notes" not in plain and "rejected" not in plain


def test_shot_guide_reaches_images_and_agent_2():
    from app.composition import SHOT_GUIDE
    from app.workers.script import SYSTEM

    sb = _storyboard()
    for panel in sb.panels:
        prompt = panel_prompt(sb, panel, [], [])
        assert SHOT_GUIDE[panel.purpose] in prompt and "One beat per panel" in prompt
    assert set(SHOT_GUIDE) == set(PURPOSES)
    assert "shot type, focal point" in SYSTEM and SHOT_GUIDE["comparison_reveal"] in SYSTEM


def test_kristen_panels_and_rewrites_leave_out_names():
    sb = _storyboard()
    kristen = next(p for p in sb.panels if p.kristen_pose)
    screen = next(p for p in sb.panels if p.purpose == "screen_setup")
    assert sb.screen_release not in panel_prompt(sb, kristen, [], [])
    assert sb.screen_release in panel_prompt(sb, screen, [], [])
    rewritten = panel_prompt(sb, screen, ["name-heavy note"], [], direction="two teens at dusk")
    assert "two teens at dusk" in rewritten and screen.illustration_direction not in rewritten
    assert "name-heavy note" not in rewritten and sb.screen_release not in rewritten


def test_veo_request_polls_and_returns_inline_clip():
    import base64 as b64

    from app.adapters.vertex import animate_image
    from app.control.clips import motion_prompt

    sent, sleeps = [], []
    replies = [{"name": "projects/p/locations/us-central1/publishers/google/models/m/operations/1"},
               {"done": False},
               {"done": True, "response": {"videos": [{"bytesBase64Encoded": b64.b64encode(b"mp4").decode(),
                                                        "mimeType": "video/mp4"}]}}]

    def post(provider, url, payload, headers, timeout):
        sent.append((url, payload))
        return replies.pop(0)

    res = animate_image(post, Tok(), project="p", location="us-central1", model="veo-3.1-fast-generate-001",
                        image=b"png", mime="image/png", prompt="move", seconds=8, usd_per_second=0.1,
                        sleep=sleeps.append)
    assert sent[0][0].startswith("https://us-central1-aiplatform.googleapis.com/v1/projects/p/locations/us-central1/")
    assert sent[0][0].endswith(":predictLongRunning") and sent[1][0].endswith(":fetchPredictOperation")
    params = sent[0][1]["parameters"]
    assert params["aspectRatio"] == "9:16" and params["generateAudio"] is False and params["durationSeconds"] == 8
    assert res.video == b"mp4" and res.cost_usd == pytest.approx(0.8) and len(sleeps) == 2

    replies[:] = [{"name": "op"}, {"done": True, "response": {"raiMediaFilteredCount": 1,
                                                              "raiMediaFilteredReasons": ["blocked"]}}]
    with pytest.raises(ProviderError, match="blocked") as exc:
        animate_image(post, Tok(), project="p", location="us-central1", model="m", image=b"png", mime="image/png",
                      prompt="move", seconds=4, usd_per_second=0.1, sleep=lambda s: None)
    assert exc.value.cost == pytest.approx(0.4)
    sb = _storyboard()
    assert "No text" not in motion_prompt(sb.panels[0]) and "cat narrator" in motion_prompt(sb.panels[0])
    assert sb.panels[1].illustration_direction in motion_prompt(sb.panels[1])


def test_veo_reference_to_video_request():
    """Kristen walks through a panel: the art and her poses go as asset references, never as a first frame."""
    from app.adapters.vertex import veo_payload

    plain = veo_payload(image=b"art", mime="image/png", prompt="move", seconds=6, resolution="720p")
    assert "image" in plain["instances"][0] and plain["parameters"]["resizeMode"] == "crop"
    ref = veo_payload(image=b"art", mime="image/png", prompt="walk", seconds=8, resolution="720p",
                      references=[(b"k1", "image/png"), (b"k2", "image/jpeg")])
    inst = ref["instances"][0]
    assert "image" not in inst and [r["referenceType"] for r in inst["referenceImages"]] == ["asset"] * 3
    assert inst["referenceImages"][2]["image"]["mimeType"] == "image/jpeg"
    assert ref["parameters"]["aspectRatio"] == "9:16" and ref["parameters"]["durationSeconds"] == 8
    assert "resizeMode" not in ref["parameters"]
    with pytest.raises(ValueError, match="8 seconds"):
        veo_payload(image=b"a", mime="image/png", prompt="p", seconds=6, resolution="720p", references=[])
    with pytest.raises(ValueError, match="at most 3"):
        veo_payload(image=b"a", mime="image/png", prompt="p", seconds=8, resolution="720p",
                    references=[(b"x", "image/png")] * 3)
