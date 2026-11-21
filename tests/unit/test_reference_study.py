"""Reference study without network: Vertex auth, Gemini calls, the study contract, playbook parsing."""
import base64
import json

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from app.adapters.http import ProviderError
from app.adapters.vertex import GeminiVertex, ServiceAccountToken, signed_jwt, youtube_watch_url
from app.config import REPO_ROOT
from app.contracts.references import Moment, StudyResult, strip_long_quotes
from app.control.references import SHAPE, playbook_formats, playbook_sources, study

PLAYBOOK = REPO_ROOT / "FORMAT_PLAYBOOK.md"


@pytest.fixture
def key_file(tmp_path):
    k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                          serialization.NoEncryption()).decode()
    data = {"type": "service_account", "client_email": "comic-spy-render@p.iam.gserviceaccount.com",
            "private_key": pem, "private_key_id": "abc", "token_uri": "https://oauth2.googleapis.com/token"}
    path = tmp_path / "vertex.json"
    path.write_text(json.dumps(data))
    return path, k.public_key(), data


def _b64d(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def test_jwt_is_signed_with_the_service_account_key(key_file):
    _, public, data = key_file
    jwt = signed_jwt(data, now=1_000)
    head, claims, sig = jwt.split(".")
    c = json.loads(_b64d(claims))
    assert c["iss"] == data["client_email"] and c["aud"] == data["token_uri"] and c["exp"] == 4_600
    public.verify(_b64d(sig), f"{head}.{claims}".encode(), padding.PKCS1v15(), hashes.SHA256())


def test_token_is_cached_until_near_expiry(key_file):
    path, _, _ = key_file
    now = [1000.0]
    calls = []

    def post(provider, url, form, timeout):
        calls.append(form)
        return {"access_token": f"tok{len(calls)}", "expires_in": 3600}

    t = ServiceAccountToken(path, timeout=5, transport=post, clock=lambda: now[0])
    assert t.get() == "tok1" and t.get() == "tok1" and len(calls) == 1
    assert calls[0]["grant_type"] == "urn:ietf:params:oauth:grant-type:jwt-bearer"
    now[0] += 3600 - 30
    assert t.get() == "tok2"


def test_placeholder_key_is_an_auth_error(tmp_path):
    p = tmp_path / "placeholder"
    p.write_text("placeholder: the real key lives outside the repo")
    with pytest.raises(ProviderError) as e:
        ServiceAccountToken(p, timeout=1)
    assert e.value.kind == "auth"


def test_youtube_urls():
    assert youtube_watch_url("https://www.youtube.com/shorts/KJUHWBx95sY") == \
        "https://www.youtube.com/watch?v=KJUHWBx95sY"
    assert youtube_watch_url("https://youtu.be/jM7Eou4bV-Q").endswith("v=jM7Eou4bV-Q")
    with pytest.raises(ValueError):
        youtube_watch_url("https://example.org/video.mp4")


class FakeToken:
    def get(self):
        return "tok"


def _gemini(transport, location="global"):
    return GeminiVertex(FakeToken(), project="comic-spy-515317", location=location, timeout=5,
                        usd_per_mtok_in=0.30, usd_per_mtok_out=2.50, transport=transport)


def test_gemini_sends_the_youtube_link_and_parses_json():
    seen = {}

    def post(provider, url, payload, headers, timeout):
        seen.update(url=url, payload=payload, headers=headers)
        return {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": '```json\n{"ok": 1}\n```'}]}}],
                "usageMetadata": {"promptTokenCount": 1_000_000, "candidatesTokenCount": 100_000}}

    r = _gemini(post).json_from_video("gemini-2.5-flash", "https://www.youtube.com/shorts/KJUHWBx95sY", "hi")
    assert r.data == {"ok": 1} and r.cost_usd == pytest.approx(0.55)
    assert seen["url"] == ("https://aiplatform.googleapis.com/v1/projects/comic-spy-515317/locations/global"
                           "/publishers/google/models/gemini-2.5-flash:generateContent")
    assert seen["payload"]["contents"][0]["parts"][0]["fileData"]["fileUri"].endswith("watch?v=KJUHWBx95sY")
    assert seen["headers"]["authorization"] == "Bearer tok"
    assert _gemini(post, "us-central1").endpoint("m").startswith("https://us-central1-aiplatform.googleapis.com/")


@pytest.mark.parametrize("resp,detail", [
    ({"candidates": [], "promptFeedback": {"blockReason": "SAFETY"}}, "SAFETY"),
    ({"candidates": [{"finishReason": "MAX_TOKENS", "content": {"parts": []}}]}, "cut off"),
    ({"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": "nope"}]}}]}, "not JSON"),
])
def test_gemini_unusable_answers(resp, detail):
    with pytest.raises(ProviderError) as e:
        _gemini(lambda *a: resp).json_from_video("m", "https://youtu.be/abcdefg", "p")
    assert detail in e.value.detail


def test_long_quotes_are_removed_short_ones_kept():
    assert strip_long_quotes('the hook says "watch this" then') == 'the hook says "watch this" then'
    long = 'narrator says "one two three four five six seven eight nine ten" here'
    assert strip_long_quotes(long) == "narrator says [quote removed] here"
    m = Moment.model_validate({"start": "0:02", "end": "0:05", "format_ids": ["F01"], "evidence_type": "quick motion",
                               "setup": 'opens with "a b c d e f g h i j k" line', "reveal": "r", "cue": "c",
                               "hold_timing": "1s", "technique": "t", "when_it_helps": "w"})
    assert "[quote removed]" in m.setup


def test_moment_validation():
    base = {"format_ids": ["F02"], "evidence_type": "e", "setup": "s", "reveal": "r", "cue": "c",
            "hold_timing": "h", "technique": "t", "when_it_helps": "w"}
    with pytest.raises(Exception):
        Moment.model_validate({**base, "start": "0:09", "end": "0:03"})
    with pytest.raises(Exception):
        Moment.model_validate({**base, "start": "nine", "end": "0:10"})
    with pytest.raises(Exception):
        Moment.model_validate({**base, "start": "0:01", "end": "0:02", "format_ids": ["F09"]})


def test_playbook_lists_five_sources_and_formats():
    src = playbook_sources(PLAYBOOK)
    assert [s.source_id for s in src] == [f"CS-REF-0{i}" for i in range(1, 6)]
    assert all("youtube.com/shorts/" in s.url for s in src)
    f = playbook_formats(PLAYBOOK)
    assert "F01 · Blink" in f and "F05 · Same Movie" in f


def test_shape_example_is_a_valid_study():
    shape = json.loads(json.dumps(SHAPE))
    shape["moments"][0]["end"] = "0:01"
    assert StudyResult.model_validate(shape).style_guide.hook_pattern == "string"


class FakeConn:
    def __init__(self):
        self.sql = []

    def execute(self, q, args=()):
        self.sql.append((q, args))

        class R:
            def fetchone(_):
                return (7,) if "RETURNING id" in q else (None,)
        return R()


class FakeGemini:
    def __init__(self, answers):
        self.answers = answers

    def json_from_video(self, model, url, prompt):
        from app.adapters.vertex import GeminiResult
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return GeminiResult(a, 1000, 200, 0.01, model)


GOOD = {"video_title": "t", "style_guide": {"hook_pattern": "asks a question", "narration_pace": "fast",
                                            "sentence_style": "short", "caption_style": "bold",
                                            "ending_pattern": "callback"},
        "moments": [{"start": "0:02", "end": "0:05", "format_ids": ["F01"], "evidence_type": "quick motion",
                     "setup": "s", "reveal": "r", "cue": "circle", "hold_timing": "1s", "technique": "t",
                     "when_it_helps": "w"},
                    {"start": "bad", "end": "0:05", "format_ids": ["F01"]}]}


def test_study_keeps_good_moments_and_reports_failures():
    conn = FakeConn()
    gem = FakeGemini([GOOD, ProviderError("vertex", "transient", "timeout", cost=0.002), GOOD])
    out = study(conn, gem, model="gemini-2.5-flash", playbook=PLAYBOOK,
                only=["CS-REF-01", "CS-REF-02", "CS-REF-03"], max_cost=1.0)
    assert [(o.source_id, o.moments, bool(o.error)) for o in out] == \
        [("CS-REF-01", 1, False), ("CS-REF-02", 0, True), ("CS-REF-03", 1, False)]
    inserts = [a for q, a in conn.sql if q.strip().startswith("INSERT INTO reference_moments")]
    assert [a[0] for a in inserts] == ["CS-REF-01-M01", "CS-REF-03-M01"]


def test_study_stops_at_the_cost_cap_and_on_auth_errors():
    out = study(FakeConn(), FakeGemini([GOOD]), model="m", playbook=PLAYBOOK,
                only=["CS-REF-01", "CS-REF-02"], max_cost=0.005)
    assert out[1].error.startswith("skipped")
    with pytest.raises(ProviderError):
        study(FakeConn(), FakeGemini([ProviderError("vertex", "auth", "denied", 403)]), model="m",
              playbook=PLAYBOOK, only=["CS-REF-01"], max_cost=1.0)


def test_a_retired_model_stops_the_run_with_a_clear_message():
    from app.control.references import ReferenceError as RefErr
    gone = ProviderError("vertex", "request", "Publisher model ... was not found", 404)
    with pytest.raises(RefErr, match="REFERENCE_MODEL"):
        study(FakeConn(), FakeGemini([gone, GOOD]), model="gemini-2.5-flash", playbook=PLAYBOOK,
              only=["CS-REF-01", "CS-REF-02"], max_cost=1.0)
