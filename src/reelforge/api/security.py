"""Who may talk to the local engine.

The engine listens on 127.0.0.1 only, but any web page open in the user's browser can still send requests to
127.0.0.1. This middleware makes sure that only ReelForge's own UIs can use it:

* Host check: the Host header must be localhost / 127.0.0.1 (defeats DNS-rebinding attacks).
* Origin check: a request that carries an Origin header must come from the local UI (any port on 127.0.0.1 /
  localhost) or from the hosted web app (HOSTED_UI_ORIGINS, plus REELFORGE_ALLOWED_ORIGINS, comma-separated).
  Other origins get 403 and no CORS headers, so their scripts cannot read anything.
* CSRF: every state-changing request (not GET/HEAD/OPTIONS) must carry `X-ReelForge: 1`. A custom header forces the
  browser to send a CORS preflight first, which other origins fail; plain HTML form posts cannot set it.
* Other sites: a page elsewhere cannot make the browser load pictures or videos from /api (Sec-Fetch-Site).
* Every answer tells the browser to run only the app's own scripts and never to show the app inside another page.
* CORS + Private Network Access: allowed origins get Access-Control-Allow-Origin, and preflights are answered,
  including Chrome's `Access-Control-Request-Private-Network` (a public https page calling a loopback address).
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Awaitable, Callable

# Web pages that may use the engine besides its own. None: there is no hosted web app any more, and an address that was given
# up can be taken by anyone.
HOSTED_UI_ORIGINS: tuple[str, ...] = ()

CSRF_HEADER = "x-reelforge"
_LOCAL_ORIGIN = re.compile(r"^http://(127\.0\.0\.1|localhost)(:\d+)?$")
_LOCAL_HOSTS = {"127.0.0.1", "localhost", "testserver"}  # testserver = FastAPI TestClient
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

HEADERS = [
    (b"content-security-policy", b"default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; "
                                 b"connect-src 'self' http://127.0.0.1:* http://localhost:*; object-src 'none'; base-uri 'none'; form-action 'self'; "
                                 b"frame-ancestors 'none'"),
    (b"x-content-type-options", b"nosniff"), (b"x-frame-options", b"DENY"), (b"referrer-policy", b"no-referrer")]

Scope = dict[str, Any]
Receive = Callable[[], Awaitable[dict[str, Any]]]
Send = Callable[[dict[str, Any]], Awaitable[None]]


def allowed_origins() -> set[str]:
    extra = {o.strip().rstrip("/") for o in os.environ.get("REELFORGE_ALLOWED_ORIGINS", "").split(",") if o.strip()}
    return set(HOSTED_UI_ORIGINS) | extra


def origin_allowed(origin: str) -> bool:
    return bool(_LOCAL_ORIGIN.match(origin)) or origin.rstrip("/") in allowed_origins()


def _host_allowed(host: str) -> bool:
    name = host.rsplit(":", 1)[0] if not host.startswith("[") else host.split("]")[0] + "]"
    return name in _LOCAL_HOSTS or name == "[::1]"


class LocalEngineGuard:
    def __init__(self, app: Callable[[Scope, Receive, Send], Awaitable[None]]) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        method = scope["method"].upper()
        origin = headers.get("origin", "")

        if not _host_allowed(headers.get("host", "")):
            await _deny(send, "Requests must be addressed to 127.0.0.1 or localhost.")
            return
        if origin and origin != "null" and not origin_allowed(origin):
            await _deny(send, f"Origin {origin} is not allowed to use this ReelForge engine.")
            return
        if origin == "null":
            await _deny(send, "Opaque origins are not allowed.")
            return

        # a picture or a video asked for by another website carries no Origin, but the browser says where it comes from
        if not origin and headers.get("sec-fetch-site") == "cross-site" and scope["path"].startswith("/api") and not allowed_origins():
            await _deny(send, "Other websites cannot use this app.")
            return

        if method == "OPTIONS" and "access-control-request-method" in headers:
            h = _cors_headers(origin)
            h += [(b"access-control-allow-methods", b"GET, POST, PUT, DELETE, OPTIONS"),
                  (b"access-control-allow-headers",
                   headers.get("access-control-request-headers", "content-type, x-reelforge").encode("latin-1")),
                  (b"access-control-max-age", b"600")]
            if headers.get("access-control-request-private-network") == "true":
                h.append((b"access-control-allow-private-network", b"true"))
            await send({"type": "http.response.start", "status": 204, "headers": h})
            await send({"type": "http.response.body", "body": b""})
            return

        if method not in _SAFE_METHODS and headers.get(CSRF_HEADER) != "1":
            await _deny(send, "Missing X-ReelForge header (state-changing requests must come from the ReelForge UI).")
            return

        cors = _cors_headers(origin)

        async def send_with_cors(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.start":
                message = {**message, "headers": list(message.get("headers", [])) + cors + HEADERS}
            await send(message)

        await self.app(scope, receive, send_with_cors)


def _cors_headers(origin: str) -> list[tuple[bytes, bytes]]:
    if not origin:
        return []
    return [(b"access-control-allow-origin", origin.encode("latin-1")), (b"vary", b"Origin")]


async def _deny(send: Send, message: str) -> None:
    body = json.dumps({"error": {"code": "forbidden", "message": message, "fix": ""}}).encode()
    await send({"type": "http.response.start", "status": 403,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})
