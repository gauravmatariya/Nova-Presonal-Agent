"""Deny access to the desktop sidecar outside its owning Electron session."""
import hmac
import json
import os
import sys
from typing import Optional
from starlette.responses import JSONResponse

_SESSION_TOKEN_BYTES: Optional[bytes] = None


def get_session_token() -> bytes:
    """Resolve and cache NOVA_SESSION_TOKEN while scrubbing it from os.environ."""
    global _SESSION_TOKEN_BYTES
    env_token = os.environ.pop("NOVA_SESSION_TOKEN", "")
    if env_token:
        _SESSION_TOKEN_BYTES = env_token.encode("utf-8")
    return _SESSION_TOKEN_BYTES or b""


def permissions() -> dict:
    try:
        return json.loads(os.environ.get("NOVA_PERMISSIONS", "{}"))
    except Exception:
        return {}


def restricted() -> bool:
    return ("NOVA_PERMISSIONS" in os.environ or getattr(sys, "frozen", False)) and not all(
        permissions().get(k) is True for k in ("files", "screen", "automation")
    )


def _enforced() -> bool:
    return bool(get_session_token() or getattr(sys, "frozen", False) or "NOVA_PERMISSIONS" in os.environ)


def _authorize_request(scope, token: bytes) -> bool:
    path = scope.get("path", "/")
    headers = dict(scope.get("headers") or ())
    public = {
        "/", "/health", "/api/status", "/api/nova/health", "/api/nova/metrics",
        "/api/system-status", "/api/metrics", "/api/intelligence/greeting",
        "/api/chat", "/api/chat/stream", "/api/tts", "/api/tts/voices",
    }
    safe_auth_prefixes = (
        "/api/voice/interaction/",
        "/api/memory/",
        "/api/user-memory",
        "/api/master/agents",
        "/api/tasks/interrupted",
    )

    if token or getattr(sys, "frozen", False):
        ok = len(token) >= 32 and hmac.compare_digest(token, headers.get(b"x-nova-session", b""))
    else:
        ok = True

    if not ok:
        return False

    if "NOVA_PERMISSIONS" not in os.environ and not getattr(sys, "frozen", False):
        # Even without NOVA_PERMISSIONS set explicitly, block camera/multimodal endpoints by default.
        if "/api/camera" in path or "camera" in path or path.startswith("/api/multimodal/"):
            return False
        return True

    perms = permissions()
    if "/api/camera" in path or "camera" in path or path.startswith("/api/multimodal/"):
        return perms.get("camera") is True
    if path.startswith(("/api/voice/stt", "/api/wake/", "/ws/wake-stream", "/api/voice/live")):
        return perms.get("microphone") is True
    if path.startswith(("/api/plugins/", "/api/files/", "/api/images/", "/api/documents/")):
        return perms.get("files") is True
    if path.startswith(("/api/screen", "/api/vision", "/api/ocr", "/api/perception")):
        return perms.get("screen") is True
    if path.startswith(("/api/execute", "/api/action", "/api/automation", "/api/os", "/api/browser", "/api/windows")):
        return perms.get("automation") is True
    if path in public:
        return True
    if path.startswith(("/api/nova/", "/api/system/")):
        if path == "/api/system/resource-mode" and scope.get("method") == "GET":
            return True
        return perms.get("automation") is True
    if path.startswith(safe_auth_prefixes):
        return True
    return not restricted()


class ReleaseGuardMiddleware:
    """ASGI middleware protecting both HTTP and WebSocket endpoints on the FastAPI app."""

    def __init__(self, app):
        self.app = app
        get_session_token()

    async def __call__(self, scope, receive, send):
        kind = scope.get("type")
        if kind not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        token = get_session_token()
        if not token and not getattr(sys, "frozen", False) and "NOVA_PERMISSIONS" not in os.environ:
            return await self.app(scope, receive, send)
        if kind == "http" and scope.get("method") == "OPTIONS":
            return await JSONResponse({}, status_code=200, headers={
                "Access-Control-Allow-Origin": "*",
                "Access-Control-Allow-Methods": "GET, POST, PUT, DELETE, OPTIONS",
                "Access-Control-Allow-Headers": "content-type, x-nova-session",
            })(scope, receive, send)
        if not _authorize_request(scope, token):
            if kind == "websocket":
                return await send({"type": "websocket.close", "code": 1008})
            return await JSONResponse({"detail": "Sign in and check Nova permissions"}, status_code=403)(scope, receive, send)
        return await self.app(scope, receive, send)


def protect(app):
    if getattr(app, "_nova_release_guarded", False):
        return app
    token = get_session_token()
    if any(getattr(m, "cls", None) is ReleaseGuardMiddleware for m in getattr(app, "user_middleware", ())):
        return app
    if not token and not getattr(sys, "frozen", False) and "NOVA_PERMISSIONS" not in os.environ:
        return app
    middleware = ReleaseGuardMiddleware(app)
    middleware._nova_release_guarded = True
    return middleware
