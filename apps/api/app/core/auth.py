"""Single-operator session authentication; production requires explicit secrets."""
import hashlib
import hmac
import secrets
import time
from collections import defaultdict, deque
from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, Field
from starlette.datastructures import Headers
from starlette.requests import HTTPConnection
from starlette.responses import JSONResponse
from app.core.config import settings

COOKIE = "omegabot_session"
TTL = 8 * 3600
_attempts = defaultdict(deque)


def validate_configuration():
    if settings.is_production or settings.ADMIN_PASSWORD:
        if len(settings.ADMIN_PASSWORD or "") < 12 or len(settings.SECRET_KEY) < 32 or "change-me" in settings.SECRET_KEY:
            raise RuntimeError("Set ADMIN_PASSWORD (12+ characters) and random SECRET_KEY (32+ characters)")
    if settings.is_production and any(not o.startswith("https://") for o in settings.CORS_ORIGINS):
        raise RuntimeError("Production CORS_ORIGINS must be explicit HTTPS origins")


def signature(payload):
    return hmac.new(settings.SECRET_KEY.encode(), payload.encode(), hashlib.sha256).hexdigest()


def new_session():
    payload = f"{int(time.time()) + TTL}.{secrets.token_hex(16)}"
    return f"{payload}.{signature(payload)}"


def valid_session(token):
    try:
        payload, mac = token.rsplit(".", 1)
        expiry, _ = payload.split(".", 1)
        return int(expiry) > time.time() and hmac.compare_digest(signature(payload), mac)
    except (AttributeError, ValueError):
        return False


def authorized(connection):
    return not settings.ADMIN_PASSWORD and not settings.is_production or valid_session(connection.cookies.get(COOKIE, ""))


class AuthMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        kind, path = scope["type"], scope.get("path", "")
        if kind not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        connection = HTTPConnection(scope)
        origin = connection.headers.get("origin")
        unsafe = kind == "websocket" or scope.get("method") not in ("GET", "HEAD", "OPTIONS")
        if unsafe and origin and origin not in settings.CORS_ORIGINS:
            if kind == "websocket":
                return await send({"type": "websocket.close", "code": 1008})
            return await JSONResponse({"detail": "Origin not permitted"}, status_code=403)(scope, receive, send)
        public = path in ("/health", "/api/health", "/api/auth/status", "/api/auth/login", "/api/auth/logout")
        if not public and scope.get("method") != "OPTIONS" and not authorized(connection):
            if kind == "websocket":
                return await send({"type": "websocket.close", "code": 1008})
            return await JSONResponse({"detail": "Sign in required"}, status_code=401)(scope, receive, send)
        await self.app(scope, receive, send)


class Login(BaseModel):
    password: str = Field(max_length=512)


def install_auth(app: FastAPI):
    @app.get("/api/auth/status")
    async def status(request: Request):
        return {"required": bool(settings.ADMIN_PASSWORD or settings.is_production), "authorized": authorized(request)}

    @app.post("/api/auth/login")
    async def login(data: Login, request: Request, response: Response):
        key = request.client.host if request.client else "unknown"
        attempts = _attempts[key]
        now = time.monotonic()
        while attempts and attempts[0] < now - 60:
            attempts.popleft()
        if len(attempts) >= 5:
            raise HTTPException(429, "Too many attempts; wait one minute")
        if not settings.ADMIN_PASSWORD or not hmac.compare_digest(data.password.encode(), settings.ADMIN_PASSWORD.encode()):
            attempts.append(now)
            raise HTTPException(401, "Invalid password")
        attempts.clear()
        response.set_cookie(COOKIE, new_session(), max_age=TTL, httponly=True,
                            secure=settings.is_production, samesite="strict", path="/")
        return {"authorized": True}

    @app.post("/api/auth/logout")
    async def logout(response: Response):
        response.delete_cookie(COOKIE, path="/", secure=settings.is_production, httponly=True, samesite="strict")
        return {"authorized": False}
