"""One-time YouTube sign-in for the publisher (`scripts/youtube_connect.sh`).

The owner signs in to Google in their own browser and approves upload access for Comic Spy's OAuth client
(type Desktop app). Google sends the browser back to http://localhost:PORT, which this command listens on
(the script maps that port from the container). The refresh token, client ID and secret, and the channel's
ID go to one file outside the repo (chmod 600) that only the publisher mounts. Nothing secret is printed.
"""
from __future__ import annotations

import json
import os
import secrets
import tempfile
import threading
import urllib.parse
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Callable

from app.adapters.youtube import (SCOPES, Credentials, YouTube, auth_url, exchange_code, load_client, pkce_pair,
                                  urllib_send)

DONE_PAGE = (b"<!DOCTYPE html><html><body style='font:18px system-ui;margin:40px'><h2>Comic Spy is connected "
             b"to YouTube.</h2><p>You can close this tab and go back to the terminal.</p></body></html>")


class AuthError(RuntimeError):
    pass


def wait_for_code(host: str, port: int, state: str, timeout: float = 600) -> str:
    """Serve one redirect from Google and return the authorization code."""
    result: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            if "code" not in q and "error" not in q:
                self.send_response(404)
                self.end_headers()
                return
            if q.get("state", [""])[0] != state:
                result["error"] = "the sign-in reply didn't match this request (state); try again"
            elif "error" in q:
                result["error"] = f"Google sign-in was not completed: {q['error'][0]}"
            else:
                result["code"] = q["code"][0]
            self.send_response(200)
            self.send_header("content-type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(DONE_PAGE if "code" in result else b"Sign-in failed; see the terminal.")

        def log_message(self, *args):  # keep the code out of the logs
            pass

    server = HTTPServer((host, port), Handler)
    server.timeout = 1
    deadline = threading.Event()
    timer = threading.Timer(timeout, deadline.set)
    timer.start()
    try:
        while not result and not deadline.is_set():
            server.handle_request()
    finally:
        timer.cancel()
        server.server_close()
    if "error" in result:
        raise AuthError(result["error"])
    if "code" not in result:
        raise AuthError(f"no sign-in within {int(timeout)} seconds")
    return result["code"]


def write_private(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".youtube-")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def connect(client_file: Path, out_file: Path, *, port: int = 8765, host: str = "0.0.0.0",
            show: Callable[[str], None] = print, send=urllib_send,
            wait: Callable[[str, int, str], str] = wait_for_code) -> dict:
    try:
        client = load_client(client_file)
    except (OSError, ValueError) as exc:
        raise AuthError(f"can't use {client_file.name}: {exc}") from None
    verifier, challenge = pkce_pair()
    state = secrets.token_urlsafe(24)
    redirect = f"http://localhost:{port}"
    show(auth_url(client, redirect, state, challenge))
    code = wait(host, port, state)
    tokens = exchange_code(client, code, verifier, redirect, send=send)
    creds = Credentials(client.client_id, client.client_secret, tokens["refresh_token"])
    channel = YouTube(creds, send=send).my_channel()
    write_private(out_file, {"client_id": client.client_id, "client_secret": client.client_secret,
                             "refresh_token": tokens["refresh_token"], "channel_id": channel["id"],
                             "channel_title": channel["title"], "scopes": list(SCOPES),
                             "connected_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    return channel
