"""The station's web server: a small JSON API plus the single-page app in ./static (standard library only).

Only this computer can reach it: Docker publishes it on 127.0.0.1, requests must name localhost as their Host
(so another website can't reach it by DNS tricks), and every change needs a custom header and a JSON body, which
browsers never send cross-site without a preflight this server doesn't answer.
"""
from __future__ import annotations

import json
import logging
import mimetypes
import re
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from app.station import actions, queries
from app.station.actions import ActionError
from app.station.queries import NotFound

log = logging.getLogger("comic_spy.station")

STATIC = Path(__file__).resolve().parent / "static"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "[::1]", "::1"}
ACTION_HEADER = "X-Comic-Spy-Station"
MAX_BODY = 64 * 1024
CODE = re.compile(r"^CS-[0-9]{3,}$")


@dataclass
class Response:
    status: int
    body: bytes = b""
    headers: dict[str, str] = field(default_factory=dict)


def _json(status: int, data: Any) -> Response:
    return Response(status, json.dumps(data, default=queries.default).encode(),
                    {"Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store"})


def _err(status: int, message: str) -> Response:
    return _json(status, {"error": message})


def _code(value: Any) -> str:
    code = str(value or "").strip().upper()
    if not CODE.match(code):
        raise ActionError("choose a Short (like CS-001)")
    return code


def _int(value: Any, what: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ActionError(f"{what} must be a number") from None


MEDIA_CACHE = Path(tempfile.gettempdir()) / "comic-spy-station-media"


def serve_file(path: Path, ctype: str, byte_range: str | None) -> Response:
    """The file, or the byte range asked for (Safari needs ranges to play video)."""
    size = path.stat().st_size
    headers = {"Content-Type": ctype, "Accept-Ranges": "bytes", "Cache-Control": "private, max-age=300"}
    m = re.fullmatch(r"bytes=(\d*)-(\d*)", (byte_range or "").strip())
    if not m or (not m.group(1) and not m.group(2)):
        return Response(200, path.read_bytes(), headers)
    if m.group(1):
        start = int(m.group(1))
        end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
    else:   # the last N bytes
        start, end = max(0, size - int(m.group(2))), size - 1
    if start >= size or start > end:
        return Response(416, b"", {**headers, "Content-Range": f"bytes */{size}"})
    with path.open("rb") as f:
        f.seek(start)
        data = f.read(end - start + 1)
    return Response(206, data, {**headers, "Content-Range": f"bytes {start}-{end}/{size}"})


class Station:
    """Routes requests to queries and actions. ``connect(url)`` is app.db.connect; ``store`` an ObjectStore."""

    def __init__(self, settings, connect: Callable, store, chat_client=None):
        self.settings = settings
        self.connect = connect
        self.store = store
        self.chat_client = chat_client
        media = urlsplit(settings.s3_public_endpoint_url or "")
        self.media_origin = f"{media.scheme}://{media.netloc}" if media.netloc else ""

    # --- plumbing ----------------------------------------------------------------------------------------------

    def _db(self, fn: Callable[[Any], Any]) -> Any:
        with self.connect(self.settings.database_url) as conn:
            return fn(conn)

    def security_headers(self) -> dict[str, str]:
        return {"Content-Security-Policy": "default-src 'self'; img-src 'self'; media-src 'self'; "
                                           "style-src 'self'; script-src 'self'; frame-ancestors 'none'; "
                                           "base-uri 'none'; form-action 'none'",
                "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer"}

    def handle(self, method: str, target: str, headers: dict[str, str], body: bytes) -> Response:
        headers = {k.lower(): v for k, v in headers.items()}
        host = headers.get("host", "")
        hostname = host.rsplit(":", 1)[0] if not host.startswith("[") else host.split("]")[0] + "]"
        if hostname.lower() not in LOCAL_HOSTS:
            return _err(403, "the station only answers on localhost")
        url = urlsplit(target)
        path, query = url.path, {k: v[-1] for k, v in parse_qs(url.query).items()}
        try:
            if method == "GET":
                return self.get(path, query, headers.get("range"))
            if method == "POST":
                if headers.get(ACTION_HEADER.lower()) != "1":
                    return _err(403, "changes must come from the station page")
                origin = headers.get("origin")
                if origin and urlsplit(origin).hostname not in {h.strip("[]") for h in LOCAL_HOSTS}:
                    return _err(403, "changes must come from the station page")
                if "application/json" not in headers.get("content-type", ""):
                    return _err(415, "send JSON")
                if len(body) > MAX_BODY:
                    return _err(413, "that request is too large")
                try:
                    data = json.loads(body or b"{}")
                except json.JSONDecodeError:
                    return _err(400, "that request isn't valid JSON")
                if not isinstance(data, dict):
                    return _err(400, "send a JSON object")
                return self.post(path, data)
            return _err(405, "method not allowed")
        except NotFound as exc:
            return _err(404, str(exc))
        except ActionError as exc:
            return _err(400, str(exc))
        except Exception as exc:
            if getattr(exc, "sqlstate", None) == "42501":
                return _err(403, "your database login isn't allowed to do that (the station needs a login with the "
                                 f"operator and editor roles): {str(exc).splitlines()[0][:200]}")
            log.exception("station request failed: %s %s", method, path)
            return _err(500, f"something went wrong: {type(exc).__name__}: {str(exc).splitlines()[0][:300] if str(exc) else ''}")

    # --- reads -------------------------------------------------------------------------------------------------

    def get(self, path: str, q: dict[str, str], byte_range: str | None = None) -> Response:
        if path in ("/", "/index.html"):
            return self.static("index.html")
        if path == "/favicon.ico":
            return Response(204)
        if path.startswith("/static/"):
            return self.static(path[len("/static/"):])
        if path == "/api/overview":
            return _json(200, self._db(lambda c: self.overview(c, q.get("episode"))))
        if path == "/api/topics":
            return _json(200, self._db(lambda c: queries.next_topics(c, q.get("q", ""))))
        if m := re.fullmatch(r"/api/agent/([1-6])", path):
            code = _code(q.get("episode"))
            return _json(200, self._db(lambda c: queries.agent_view(c, self.settings, code, int(m.group(1)))))
        if path == "/api/approvals":
            return _json(200, self._db(queries.approvals))
        if path == "/api/history":
            kind = q.get("type", "")
            if kind and kind not in queries.HISTORY_TYPES:
                raise ActionError(f"type must be one of {', '.join(queries.HISTORY_TYPES)}")
            return _json(200, self._db(lambda c: queries.history(c, kind, q.get("q", "")[:100])))
        if path == "/api/chats":
            return _json(200, self._db(queries.chats))
        if m := re.fullmatch(r"/api/chats/(\d+)", path):
            return _json(200, self._db(lambda c: queries.chat_messages(c, int(m.group(1)))))
        if m := re.fullmatch(r"/media/(render|image)/(\d+)", path):
            return self.media(m.group(1), int(m.group(2)), byte_range)
        if m := re.fullmatch(r"/practice/(CS-[0-9]{3,})/([^/]+)", path):
            return self.practice_video(m.group(1), m.group(2), byte_range)
        if m := re.fullmatch(r"/media/cast3d/([a-z][a-z0-9_]{1,40})", path):
            from app.control.cast3d import preview

            pic = preview(m.group(1))
            return serve_file(pic, "image/png", byte_range) if pic else _err(404, "no turnaround picture yet")
        return _err(404, "not found")

    def overview(self, conn, code: str | None) -> dict:
        from app.control.access import whoami

        user, roles = whoami(conn)
        eps = queries.episodes(conn)
        if code:
            code = _code(code)
        elif eps:
            code = eps[0]["code"]
        waiting = queries.approvals(conn)
        return {"login": user, "roles": roles, "episodes": eps, "episode": code,
                "agents": queries.agents_summary(conn, code) if code else [],
                "spend": queries.spend(conn, self.settings), "approvals": waiting["count"],
                "youtube_channel": bool(self.settings.youtube_channel_id),
                "chat_ready": bool(self.settings.anthropic_api_key),
                "chat_estimate": queries.chat_estimate(conn),
                "research_cap": self.settings.research_max_cost_usd}

    def static(self, name: str) -> Response:
        path = (STATIC / name).resolve()
        if STATIC not in path.parents or not path.is_file():
            return _err(404, "not found")
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "text/javascript"):
            ctype += "; charset=utf-8"
        return Response(200, path.read_bytes(), {"Content-Type": ctype, "Cache-Control": "no-cache"})

    def media(self, kind: str, ident: int, byte_range: str | None = None) -> Response:
        """A render or panel image, served by the station itself (fetched once from storage into a local cache),
        so the page never depends on the browser reaching the storage server directly."""
        sql = ("SELECT a.object_key, a.content_type, a.sha256 FROM renders r JOIN assets a ON a.id = r.media_asset_id "
               "WHERE r.id = %s" if kind == "render" else
               "SELECT a.object_key, a.content_type, a.sha256 FROM panel_images p JOIN assets a ON a.id = p.asset_id "
               "WHERE p.id = %s")
        row = self._db(lambda c: c.execute(sql, (ident,)).fetchone())
        if row is None:
            return _err(404, "no such media")
        key, ctype, sha = row
        cached = MEDIA_CACHE / f"{sha}"
        if not cached.is_file():
            MEDIA_CACHE.mkdir(parents=True, exist_ok=True)
            tmp = MEDIA_CACHE / f".{sha}.{threading.get_ident()}.part"
            self.store.fetch(key, tmp)
            tmp.replace(cached)
        return serve_file(cached, ctype or "application/octet-stream", byte_range)

    def practice_video(self, code: str, name: str, byte_range: str | None) -> Response:
        """A practice video from build/renders (mounted read-only), so you can watch the exact file you pick."""
        from app.control.promote import PromoteError, practice_file

        try:
            path = practice_file(code, name)
        except PromoteError:
            return _err(404, "no such practice video")
        return serve_file(path, "video/mp4", byte_range)

    # --- changes -----------------------------------------------------------------------------------------------

    def post(self, path: str, d: dict) -> Response:
        s = self.settings
        if path == "/api/projects":
            code = _code(d.get("episode"))
            return _json(200, self._db(lambda c: actions.start_research(c, code)))
        if m := re.fullmatch(r"/api/agent/([1-6])/notes", path):
            code = _code(d.get("episode"))
            return _json(200, self._db(lambda c: actions.add_note(c, code, int(m.group(1)), str(d.get("text") or ""))))
        if path == "/api/actions":
            code, action = _code(d.get("episode")), d.get("action")
            run = {
                "start_research": lambda c: actions.start_research(c, code),
                "rerun_research": lambda c: actions.rerun_research(c, code),
                "revise_storyboard": lambda c: actions.revise_storyboard(c, code),
                "draw_panels": lambda c: actions.draw_panels(c, s, code, d.get("panels") or None),
                "retry_job": lambda c: actions.retry_job(c, _int(d.get("job_id"), "job_id")),
                "use_practice_cut": lambda c: actions.use_practice_cut(c, code, str(d.get("file") or "")),
            }.get(action)
            if run is None:
                raise ActionError(f"unknown action {action!r}")
            return _json(200, self._db(run))
        if path == "/api/approvals/final":
            code, rid = _code(d.get("episode")), _int(d.get("render_id"), "render_id")
            sha, title = str(d.get("sha256") or ""), d.get("title")
            return _json(200, self._db(lambda c: actions.approve_final(c, s, code, rid, sha,
                                                                       str(title) if title else None)))
        if path == "/api/approvals/animatic":
            code, rid = _code(d.get("episode")), _int(d.get("render_id"), "render_id")
            return _json(200, self._db(lambda c: actions.approve_animatic(c, code, rid)))
        if path == "/api/approvals/image":
            code = _code(d.get("episode"))
            return _json(200, self._db(lambda c: actions.decide_image(c, code, str(d.get("panel") or ""),
                                                                      str(d.get("decision") or ""), d.get("note"))))
        if path == "/api/approvals/cast3d":
            slug, sha = str(d.get("slug") or ""), str(d.get("sha256") or "")
            return _json(200, self._db(lambda c: actions.decide_cast3d(c, slug, sha, str(d.get("decision") or ""),
                                                                       d.get("note"))))
        if path == "/api/approvals/send-back":
            code = _code(d.get("episode"))
            return _json(200, self._db(lambda c: actions.send_back(c, code, str(d.get("note") or ""))))
        if path == "/api/chat":
            code = _code(d["episode"]) if d.get("episode") else None
            chat_id = _int(d["chat_id"], "chat_id") if d.get("chat_id") else None
            return _json(200, self._db(lambda c: actions.chat(c, s, chat_id, code, str(d.get("message") or ""),
                                                              self.chat_client)))
        return _err(404, "not found")


def make_handler(station: Station) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "ComicSpyStation"
        sys_version = ""

        def _serve(self, method: str) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                resp = _err(413, "that request is too large")
            else:
                body = self.rfile.read(length) if length else b""
                resp = station.handle(method, self.path, dict(self.headers.items()), body)
            self.send_response(resp.status)
            for k, v in {**station.security_headers(), **resp.headers}.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(resp.body)))
            self.end_headers()
            if method != "HEAD":
                self.wfile.write(resp.body)

        def do_GET(self):
            self._serve("GET")

        def do_POST(self):
            self._serve("POST")

        def log_message(self, fmt, *args):  # one quiet line per request, no bodies
            log.info("%s %s", self.command, self.path.split("?")[0])

    return Handler


def serve(settings, host: str = "127.0.0.1", port: int = 8800) -> None:
    from app.adapters.storage import store_from_settings
    from app.db import connect

    station = Station(settings, connect, store_from_settings(settings))
    httpd = ThreadingHTTPServer((host, port), make_handler(station))
    log.info("Production Station on http://localhost:%s", port)
    try:
        httpd.serve_forever()
    finally:
        httpd.server_close()
