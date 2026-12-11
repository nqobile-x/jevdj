"""Local-only request guard.

NQ DJ's backend listens on 127.0.0.1 (the desktop app always uses port 47815), so the network
cannot reach it, but every web page open in the user's browser can. CORS only hides responses
from other sites; it does not stop a simple cross-site POST from running. Without this guard any
site could wipe what the DJ has learned (/brain/evolution/reset), retrain it, or open the
/events WebSocket and watch the live set.

Rules, checked before any route runs:
- Host must be a loopback name. A DNS-rebinding page arrives with its own domain as Host.
- Unsafe methods (POST, PUT, PATCH, DELETE) and WebSocket handshakes must come from this app:
  same origin, or the Vite dev server origin. A browser always sends Origin on those.
- With no Origin header (curl, tests, the desktop shell), a request a browser marked
  Sec-Fetch-Site: cross-site is still refused.
Safe reads (GET, HEAD, OPTIONS) pass; CORS keeps their responses away from other sites.
"""

from __future__ import annotations

from typing import Any, Awaitable, Callable, Iterable
from urllib.parse import urlsplit

Scope = dict[str, Any]
Receive = Callable[[], Awaitable[dict[str, Any]]]
Send = Callable[[dict[str, Any]], Awaitable[None]]

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "testserver"})  # testserver: Starlette TestClient
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def _host_name(host_header: str) -> str:
    """'127.0.0.1:8000' -> '127.0.0.1', '[::1]:8000' -> '::1'."""
    h = host_header.strip().lower()
    if h.startswith("["):
        return h[1:h.find("]")] if "]" in h else h
    return h.rsplit(":", 1)[0] if h.count(":") == 1 else h


class LocalOnlyGuard:
    def __init__(self, app: Callable[..., Awaitable[None]], allowed_origins: Iterable[str] = ()) -> None:
        self.app = app
        self.allowed_origins = frozenset(o.rstrip("/").lower() for o in allowed_origins)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers") or []}
        reason = self._refuse_reason(scope, headers)
        if reason is None:
            await self.app(scope, receive, send)
            return
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})  # policy violation, before accept
            return
        body = b'{"detail":"forbidden: requests must come from the NQ DJ app"}'
        await send({"type": "http.response.start", "status": 403,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})

    def _refuse_reason(self, scope: Scope, headers: dict[str, str]) -> str | None:
        host = headers.get("host", "")
        if _host_name(host) not in LOOPBACK_HOSTS:
            return "host"
        guarded = scope["type"] == "websocket" or scope.get("method", "GET").upper() in UNSAFE_METHODS
        if not guarded:
            return None
        origin = headers.get("origin")
        if origin is None:
            return "cross-site" if headers.get("sec-fetch-site") == "cross-site" else None
        # "null" (sandboxed frames, file:// pages) never matches below, so it is refused.
        o = origin.rstrip("/").lower()
        if o in self.allowed_origins:
            return None
        if urlsplit(o).netloc == host.strip().lower():
            return None  # same origin: the desktop app or the built UI served by this backend
        return "origin"
