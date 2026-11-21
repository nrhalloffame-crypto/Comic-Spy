"""YouTube Data API adapter, used only by the publisher and by the one-time sign-in (Milestone 4).

Standard library only. Three pieces:
  * Sign-in: OAuth 2.0 for a desktop app with PKCE and a loopback redirect. The owner approves upload access
    once; the resulting refresh token is written to a file outside the repo that only the publisher mounts.
  * Tokens: the publisher trades the refresh token for a short-lived access token before each upload.
  * Upload: resumable `videos.insert`, always private. The session URL is a credential (anyone holding it can
    upload), so it is kept in the publisher's own state directory, never in the database; the database keeps
    a reference to it. A lost response is reconciled by asking the session how much it received.

Uploads from API projects that haven't passed YouTube's audit are locked to private, which is what Comic Spy
wants anyway: the editor checks the private video in YouTube Studio before anything is public.
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import socket
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from app.adapters.http import ProviderError

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status"
CHANNELS_URL = "https://www.googleapis.com/youtube/v3/channels?part=snippet&mine=true"
# Upload a video; read the channel (to confirm which channel this is and to reconcile uploads).
SCOPES = ("https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.readonly")

Response = tuple[int, dict[str, str], bytes]
Transport = Callable[[str, str, dict[str, str], bytes | None, float], Response]


def urllib_send(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float) -> Response:
    """One HTTP exchange. Any status comes back as a response; only network failures raise."""
    req = urllib.request.Request(url, data=body, method=method, headers={"user-agent": "comic-spy/0.1", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, {k.lower(): v for k, v in (exc.headers or {}).items()}, exc.read() or b""
    except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as exc:
        raise ProviderError("youtube", "transient", f"network error: {type(exc).__name__}") from None


def _error(status: int, body: bytes, what: str) -> ProviderError:
    detail, reasons = None, []
    try:
        err = json.loads(body.decode() or "{}")
        e = err.get("error")
        if isinstance(e, dict):
            detail = e.get("message")
            reasons = [x.get("reason") for x in e.get("errors") or [] if isinstance(x, dict) and x.get("reason")]
        else:
            detail = err.get("error_description") or e
    except (ValueError, AttributeError, UnicodeDecodeError):
        detail = body[:200].decode(errors="replace")
    text = f"{what}: {detail or f'HTTP {status}'}" + (f" ({', '.join(reasons)})" if reasons else "")
    if any(r in ("quotaExceeded", "uploadLimitExceeded", "dailyLimitExceeded") for r in reasons):
        return ProviderError("youtube", "quota", text, status)
    if status in (401, 403) or "invalid_grant" in text:
        return ProviderError("youtube", "auth", text, status)
    if status in (408, 429) or status >= 500:
        return ProviderError("youtube", "transient", text, status)
    return ProviderError("youtube", "request", text, status)


# ---------------------------------------------------------------------------
# Sign-in (run once by the owner)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ClientSecret:
    client_id: str
    client_secret: str


def load_client(path: Path) -> ClientSecret:
    """The OAuth client JSON downloaded from Google Cloud (type: Desktop app)."""
    data = json.loads(path.read_text())
    inner = data.get("installed") or data.get("web") or data
    if "client_id" not in inner or "client_secret" not in inner:
        raise ValueError("this file isn't an OAuth client from Google Cloud (Desktop app)")
    if "web" in data:
        raise ValueError("this OAuth client is a Web application; create one of type Desktop app")
    return ClientSecret(inner["client_id"], inner["client_secret"])


def pkce_pair() -> tuple[str, str]:
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).rstrip(b"=").decode()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def auth_url(client: ClientSecret, redirect_uri: str, state: str, challenge: str) -> str:
    return AUTH_URL + "?" + urllib.parse.urlencode({
        "client_id": client.client_id, "redirect_uri": redirect_uri, "response_type": "code",
        "scope": " ".join(SCOPES), "access_type": "offline", "prompt": "consent", "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256", "include_granted_scopes": "true"})


def exchange_code(client: ClientSecret, code: str, verifier: str, redirect_uri: str, *,
                  send: Transport = urllib_send, timeout: float = 30) -> dict:
    body = urllib.parse.urlencode({"code": code, "client_id": client.client_id,
                                   "client_secret": client.client_secret, "redirect_uri": redirect_uri,
                                   "grant_type": "authorization_code", "code_verifier": verifier}).encode()
    status, _, data = send("POST", TOKEN_URL, {"content-type": "application/x-www-form-urlencoded"}, body, timeout)
    if status != 200:
        raise _error(status, data, "Google sign-in")
    tokens = json.loads(data)
    if not tokens.get("refresh_token"):
        raise ProviderError("youtube", "auth", "Google returned no refresh token; remove Comic Spy's access at "
                            "myaccount.google.com/permissions and sign in again")
    granted = set((tokens.get("scope") or "").split())
    if SCOPES[0] not in granted:
        raise ProviderError("youtube", "auth", "upload access wasn't granted; tick the YouTube box on the consent "
                            "screen")
    return tokens


# ---------------------------------------------------------------------------
# Publisher
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Credentials:
    client_id: str
    client_secret: str
    refresh_token: str
    channel_id: str | None = None

    @classmethod
    def load(cls, path: Path) -> "Credentials":
        d = json.loads(path.read_text())
        missing = [k for k in ("client_id", "client_secret", "refresh_token") if not d.get(k)]
        if missing:
            raise ValueError(f"publisher credentials are missing {', '.join(missing)}; run scripts/youtube_connect.sh")
        return cls(d["client_id"], d["client_secret"], d["refresh_token"], d.get("channel_id"))


class YouTube:
    def __init__(self, creds: Credentials, *, send: Transport = urllib_send, timeout: float = 120):
        self.creds, self.send, self.timeout = creds, send, timeout
        self._token: str | None = None

    def access_token(self) -> str:
        if self._token:
            return self._token
        body = urllib.parse.urlencode({"client_id": self.creds.client_id, "client_secret": self.creds.client_secret,
                                       "refresh_token": self.creds.refresh_token,
                                       "grant_type": "refresh_token"}).encode()
        status, _, data = self.send("POST", TOKEN_URL, {"content-type": "application/x-www-form-urlencoded"}, body,
                                    30)
        if status != 200:
            err = _error(status, data, "refreshing YouTube access")
            if b"invalid_grant" in data:
                err = ProviderError("youtube", "auth", "YouTube access was revoked or expired; run "
                                    "scripts/youtube_connect.sh again", status)
            raise err
        self._token = json.loads(data)["access_token"]
        return self._token

    def _auth(self) -> dict[str, str]:
        return {"authorization": f"Bearer {self.access_token()}"}

    def my_channel(self) -> dict:
        status, _, data = self.send("GET", CHANNELS_URL, self._auth(), None, 30)
        if status != 200:
            raise _error(status, data, "reading your channel")
        items = json.loads(data).get("items") or []
        if not items:
            raise ProviderError("youtube", "request", "this Google account has no YouTube channel")
        return {"id": items[0]["id"], "title": items[0]["snippet"]["title"]}

    def start_upload(self, metadata: dict, size: int) -> str:
        """Open a resumable upload session; returns the session URL (keep it secret)."""
        headers = {**self._auth(), "content-type": "application/json; charset=UTF-8",
                   "x-upload-content-length": str(size), "x-upload-content-type": "video/mp4"}
        status, h, data = self.send("POST", UPLOAD_URL, headers, json.dumps(metadata).encode(), 60)
        if status != 200 or not h.get("location"):
            raise _error(status, data, "starting the upload")
        return h["location"]

    def upload_status(self, session_url: str, size: int) -> tuple[str | None, int]:
        """(video_id, bytes received). A finished session returns the video id."""
        status, h, data = self.send("PUT", session_url, {**self._auth(), "content-range": f"bytes */{size}",
                                                          "content-length": "0"}, b"", 60)
        if status in (200, 201):
            return json.loads(data)["id"], size
        if status == 308:
            rng = h.get("range")   # "bytes=0-12345"
            return None, (int(rng.split("-")[1]) + 1) if rng else 0
        if status == 404:
            raise ProviderError("youtube", "request", "the upload session expired; start a new upload", 404)
        raise _error(status, data, "checking the upload")

    def send_bytes(self, session_url: str, media: Path, start: int = 0) -> str | None:
        """Send the file from `start`; returns the video id, or None if YouTube wants the rest later."""
        size = media.stat().st_size
        with media.open("rb") as f:
            f.seek(start)
            chunk = f.read()
        headers = {**self._auth(), "content-type": "video/mp4", "content-length": str(size - start)}
        if start:
            headers["content-range"] = f"bytes {start}-{size - 1}/{size}"
        status, _, data = self.send("PUT", session_url, headers, chunk, self.timeout)
        if status in (200, 201):
            return json.loads(data)["id"]
        if status == 308:
            return None
        raise _error(status, data, "uploading the video")


def video_metadata(snapshot: dict, *, made_for_kids: bool = False, synthetic: bool = True) -> dict:
    """videos.insert body from the approved release snapshot. Always private."""
    title = (snapshot.get("title") or "").strip()[:100]
    return {"snippet": {"title": title, "description": (snapshot.get("description") or "")[:5000],
                        "tags": list(snapshot.get("tags") or [])[:30], "categoryId": "24"},
            "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": made_for_kids,
                       "containsSyntheticMedia": synthetic, "embeddable": True}}
