"""Anonymous ownership, CSRF protection, rate limiting and API error format."""
from __future__ import annotations

import hmac
import secrets
import threading
import time
from collections import defaultdict, deque
from functools import wraps

from flask import current_app, jsonify, request, session


# ------------------------------------------------------------------ errors
class ApiError(Exception):
    def __init__(self, message, status=400, code="bad_request"):
        super().__init__(message)
        self.message, self.status, self.code = message, status, code


def error_response(message, status, code):
    return jsonify({"error": {"code": code, "message": message}}), status


# ------------------------------------------------------------------ owner
def owner_id(create=True):
    """Random anonymous token identifying this browser. Stored in the signed session cookie."""
    oid = session.get("owner")
    if not oid and create:
        oid = secrets.token_hex(16)
        session["owner"] = oid
        session.permanent = True
    return oid


# ------------------------------------------------------------------ CSRF
def csrf_token():
    tok = session.get("csrf")
    if not tok:
        tok = secrets.token_urlsafe(24)
        session["csrf"] = tok
    return tok


def check_csrf():
    """State-changing API calls must send the per-session token in X-CSRF-Token.
    Cross-site pages cannot read it, so they cannot forge requests."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    sent = request.headers.get("X-CSRF-Token", "")
    expected = session.get("csrf", "")
    if not expected or not hmac.compare_digest(sent, expected):
        raise ApiError("Your session expired. Please reload the page and try again.", 403, "csrf_failed")


# ------------------------------------------------------------------ rate limiting
class RateLimiter:
    """Sliding-window limiter kept in process memory (per worker).
    Good enough to stop casual abuse; use a shared store (Redis) if you scale out."""

    def __init__(self):
        self.hits = defaultdict(deque)
        self.lock = threading.Lock()

    def allow(self, key, limit, window):
        now = time.monotonic()
        with self.lock:
            q = self.hits[key]
            while q and q[0] <= now - window:
                q.popleft()
            if len(q) >= limit:
                return False, int(window - (now - q[0])) + 1
            q.append(now)
            if len(self.hits) > 50000:  # keep memory bounded
                self.hits.clear()
            return True, 0


limiter = RateLimiter()


def client_ip():
    if current_app.config.get("TRUST_PROXY"):
        fwd = request.headers.get("X-Forwarded-For", "")
        if fwd:
            return fwd.split(",")[0].strip()
    return request.remote_addr or "unknown"


def rate_limited(bucket):
    """Decorator: bucket is a config key like 'RATE_LIMIT_UPLOAD' holding (limit, seconds)."""
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            if current_app.config.get("RATE_LIMIT_ENABLED", True):
                limit, window = current_app.config[bucket]
                ok, retry = limiter.allow(f"{bucket}:{client_ip()}", limit, window)
                if not ok:
                    resp, status = error_response(
                        f"Too many requests. Please wait {retry} seconds and try again.", 429, "rate_limited")
                    resp.headers["Retry-After"] = str(retry)
                    return resp, status
            return fn(*a, **kw)
        return wrapper
    return deco


def security_headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    resp.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; img-src 'self' data: blob:; style-src 'self'; script-src 'self'; "
        "object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'")
    if request.path.startswith("/api/"):
        resp.headers.setdefault("Cache-Control", "no-store")
    return resp


def get_json():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError("Request body must be a JSON object", 400, "invalid_json")
    return data

