from __future__ import annotations

import hmac
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

from app.config import Settings
from app.storage import _connect  # noqa: F401


def require_internal_token(settings: Settings, authorization: str | None) -> None:
    if not settings.internal_token:
        raise HTTPException(status_code=503, detail="Internal auth is not configured.")
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Authentication required.")
    provided = authorization.split(" ", 1)[1].strip()
    if not hmac.compare_digest(provided, settings.internal_token):
        raise HTTPException(status_code=401, detail="Invalid internal token.")


class RateLimiter:
    def __init__(self, per_minute: int):
        self.per_minute = max(1, per_minute)
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = __import__("threading").Lock()

    def check(self, key: str) -> None:
        now = time.time()
        window_start = now - 60.0
        with self._lock:
            q = self._events[key]
            while q and q[0] < window_start:
                q.popleft()
            if len(q) >= self.per_minute:
                raise HTTPException(status_code=429, detail="Rate limit exceeded.")
            q.append(now)


def client_key(request: Request) -> str:
    peer = request.client.host if request.client else "unknown"
    return peer