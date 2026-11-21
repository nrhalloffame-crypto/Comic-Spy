"""YouTube adapter and sign-in without network."""
import json
import urllib.parse

import pytest

from app.adapters.http import ProviderError
from app.adapters import youtube as yt


class FakeGoogle:
    """Token endpoint, channels.list and a resumable upload session."""

    def __init__(self, *, refresh_ok=True, received_before=0):
        self.calls, self.refresh_ok, self.received = [], refresh_ok, received_before
        self.size = None

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append((method, url, dict(headers), body))
        if url == yt.TOKEN_URL:
            form = dict(urllib.parse.parse_qsl(body.decode()))
            if form["grant_type"] == "authorization_code":
                return 200, {}, json.dumps({"access_token": "a1", "refresh_token": "r1",
                                            "scope": " ".join(yt.SCOPES)}).encode()
            if not self.refresh_ok:
                return 400, {}, b'{"error": "invalid_grant", "error_description": "Token has been expired or revoked."}'
            return 200, {}, b'{"access_token": "a2", "expires_in": 3599}'
        if url == yt.CHANNELS_URL:
            return 200, {}, json.dumps({"items": [{"id": "UC123", "snippet": {"title": "Comic Spy"}}]}).encode()
        if url == yt.UPLOAD_URL:
            self.size = int(headers["x-upload-content-length"])
            return 200, {"location": "https://upload.example/session/abc"}, b""
        if url.startswith("https://upload.example/session/"):
            if headers.get("content-range", "").startswith("bytes */"):
                if self.received >= self.size:
                    return 200, {}, b'{"id": "VID123"}'
                return 308, ({"range": f"bytes=0-{self.received - 1}"} if self.received else {}), b""
            self.received = self.size
            return 200, {}, b'{"id": "VID123"}'
        raise AssertionError(url)


def test_auth_url_asks_for_offline_upload_with_pkce():
    url = yt.auth_url(yt.ClientSecret("cid", "sec"), "http://localhost:8765", "st", "chal")
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    assert q["access_type"] == "offline" and q["prompt"] == "consent" and q["code_challenge_method"] == "S256"
    assert set(q["scope"].split()) == set(yt.SCOPES) and q["redirect_uri"] == "http://localhost:8765"


def test_load_client_needs_a_desktop_client(tmp_path):
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"installed": {"client_id": "cid", "client_secret": "sec"}}))
    assert yt.load_client(p) == yt.ClientSecret("cid", "sec")
    p.write_text(json.dumps({"web": {"client_id": "cid", "client_secret": "sec"}}))
    with pytest.raises(ValueError, match="Desktop app"):
        yt.load_client(p)


def test_connect_saves_private_credentials_and_channel(tmp_path):
    from app.control.youtube_auth import connect

    client = tmp_path / "client.json"
    client.write_text(json.dumps({"installed": {"client_id": "cid", "client_secret": "sec"}}))
    out = tmp_path / "secrets" / "youtube_oauth.json"
    shown = []
    channel = connect(client, out, show=shown.append, send=FakeGoogle(), wait=lambda host, port, state: "code1")
    assert channel == {"id": "UC123", "title": "Comic Spy"} and "accounts.google.com" in shown[0]
    saved = json.loads(out.read_text())
    assert saved["refresh_token"] == "r1" and saved["channel_id"] == "UC123"
    assert oct(out.stat().st_mode & 0o777) == "0o600"
    assert yt.Credentials.load(out).refresh_token == "r1"


def test_upload_and_resume(tmp_path):
    media = tmp_path / "final.mp4"
    media.write_bytes(b"x" * 1000)
    g = FakeGoogle()
    y = yt.YouTube(yt.Credentials("cid", "sec", "r1"), send=g)
    session = y.start_upload(yt.video_metadata({"title": "T" * 120, "description": "d"}), 1000)
    body = json.loads(g.calls[-1][3])
    assert body["status"]["privacyStatus"] == "private" and len(body["snippet"]["title"]) == 100
    assert y.upload_status(session, 1000) == (None, 0)
    g.received = 400
    assert y.upload_status(session, 1000) == (None, 400)
    assert y.send_bytes(session, media, 400) == "VID123"
    assert g.calls[-1][2]["content-range"] == "bytes 400-999/1000" and len(g.calls[-1][3]) == 600
    assert y.upload_status(session, 1000) == ("VID123", 1000)


def test_revoked_access_is_an_auth_error():
    y = yt.YouTube(yt.Credentials("cid", "sec", "r1"), send=FakeGoogle(refresh_ok=False))
    with pytest.raises(ProviderError) as exc:
        y.my_channel()
    assert exc.value.kind == "auth" and "youtube_connect.sh" in str(exc.value)


def test_quota_and_server_errors_are_sorted():
    e = yt._error(403, json.dumps({"error": {"message": "over", "errors": [{"reason": "quotaExceeded"}]}}).encode(), "x")
    assert e.kind == "quota"
    assert yt._error(503, b"busy", "x").kind == "transient"
    assert yt._error(400, b'{"error": {"message": "bad title"}}', "x").kind == "request"
