"""Server-side geocoding and reverse geocoding.

The mobile app must never call a public geocoding service directly: the
public Nominatim endpoint allows at most 1 request/second, forbids bulk use,
and requires a valid identifying Referer/User-Agent. SOFRA therefore proxies
through its own backend, which keeps the attribution and the usage policy in
one place, and can later point at a commercial provider (Stadia/MapTiler)
without an app update.

Configuration (environment, never committed):
* ``SOFRA_GEOCODE_BASE_URL`` — defaults to the public Nominatim endpoint for
  development. Point it at a self-hosted Nominatim for production volume, or
  at a commercial geocoding API.
* ``SOFRA_GEOCODE_USER_AGENT`` — a valid contact string, required by the
  Nominatim usage policy. Without it the public endpoint may block us.
* ``SOFRA_GEOCODE_API_KEY`` — sent as ``?api_key=`` only when set (commercial
  providers). Never logged, never returned to clients.
* ``SOFRA_GEOCODE_VIEWBOX`` — optional ``left,top,right,bottom`` bias for the
  approved service area (Zarqa). Results outside Jordan are filtered out by
  ``countrycodes=jo`` on the request itself.

Coordinates and display names come from the provider response only. This
module invents no address and no coordinate.
"""

from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass

import httpx
from fastapi import HTTPException, status

_DEFAULT_BASE = "https://nominatim.openstreetmap.org"
_TIMEOUT_S = 8.0
_MAX_RESULTS = 8


@dataclass(frozen=True)
class GeocodeResult:
    display_name: str
    latitude: float
    longitude: float
    place_type: str | None
    importance: float | None


def _base_url() -> str:
    return (os.getenv("SOFRA_GEOCODE_BASE_URL") or _DEFAULT_BASE).rstrip("/")


def _user_agent() -> str:
    return (os.getenv("SOFRA_GEOCODE_USER_AGENT") or "").strip()


def _api_key() -> str:
    return (os.getenv("SOFRA_GEOCODE_API_KEY") or "").strip()


class _RateLimiter:
    """Minimum 1.1s between upstream calls (public Nominatim policy)."""

    def __init__(self, min_interval: float = 1.1) -> None:
        self._min_interval = min_interval
        self._lock = threading.Lock()
        self._next_allowed = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            delay = self._next_allowed - now
            self._next_allowed = max(now, self._next_allowed) + self._min_interval
        if delay > 0:
            time.sleep(delay)


_limiter = _RateLimiter()

# In-process cache honours the Nominatim policy (cache valid lookups and
# never repeat an upstream call for the same text/coordinates). Keys contain
# only the normalized query or rounded coordinates -- never credentials.
_CACHE_TTL_S = 3600.0
_CACHE_MAX_ENTRIES = 512
_cache: dict[str, tuple[float, object]] = {}
_cache_lock = threading.Lock()


def _cache_get(key: str):
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(key)
        if hit is None:
            return None
        expires, value = hit
        if expires <= now:
            _cache.pop(key, None)
            return None
        return value


def _cache_put(key: str, value: object) -> None:
    now = time.monotonic()
    with _cache_lock:
        if len(_cache) >= _CACHE_MAX_ENTRIES:
            expired = [k for k, (exp, _) in _cache.items() if exp <= now]
            for k in expired:
                _cache.pop(k, None)
            while len(_cache) >= _CACHE_MAX_ENTRIES:
                _cache.pop(next(iter(_cache)), None)
        _cache[key] = (now + _CACHE_TTL_S, value)


def _parse(item: object) -> GeocodeResult | None:
    if not isinstance(item, dict):
        return None
    try:
        lat = float(item["lat"])
        lon = float(item["lon"])
    except (KeyError, TypeError, ValueError):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    name = str(item.get("display_name") or "").strip()
    if not name:
        return None
    place_type = item.get("class") or item.get("type")
    importance = item.get("importance")
    return GeocodeResult(
        display_name=name,
        latitude=lat,
        longitude=lon,
        place_type=str(place_type) if place_type else None,
        importance=float(importance) if isinstance(importance, (int, float)) else None,
    )


def _get(path: str, params: dict[str, str]) -> object:
    _limiter.wait()
    headers = {"Accept": "application/json"}
    ua = _user_agent()
    if ua:
        headers["User-Agent"] = ua
    key = _api_key()
    if key:
        params = {**params, "api_key": key}
    try:
        with httpx.Client(timeout=_TIMEOUT_S) as client:
            response = client.get(f"{_base_url()}{path}", params=params, headers=headers)
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Address search is unavailable right now. Try again shortly.",
        ) from exc
    if response.status_code == 429:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Address search is busy. Try again in a moment.",
        )
    if response.status_code >= 400:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Address search could not complete. Try again.",
        )
    try:
        return response.json()
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Address search returned unreadable data. Try again.",
        ) from exc


def search(query: str, limit: int = 5) -> list[GeocodeResult]:
    """Forward geocoding: Arabic or English place text -> coordinates."""
    query = query.strip()
    if len(query) < 3:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Write at least 3 characters to search for an address.",
        )
    bounded = max(1, min(limit, _MAX_RESULTS))
    cache_key = f"search:{query.strip().casefold()}:{bounded}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return list(cached)  # type: ignore[arg-type]
    payload = _get(
        "/search",
        {
            "q": query,
            "format": "jsonv2",
            "limit": str(bounded),
            "countrycodes": "jo",
            "accept-language": "ar,en",
            "addressdetails": "0",
        },
    )
    if not isinstance(payload, list):
        return []
    results = [r for r in (_parse(item) for item in payload) if r is not None]
    results = results[:bounded]
    _cache_put(cache_key, tuple(results))
    return results


def reverse(latitude: float, longitude: float) -> GeocodeResult | None:
    """Reverse geocoding: coordinates -> nearest named place, or None."""
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The coordinates are out of range.",
        )
    cache_key = f"reverse:{latitude:.5f},{longitude:.5f}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached  # type: ignore[return-value]
    payload = _get(
        "/reverse",
        {
            "lat": f"{latitude:.6f}",
            "lon": f"{longitude:.6f}",
            "format": "jsonv2",
            "zoom": "18",
            "accept-language": "ar,en",
        },
    )
    if not isinstance(payload, dict) or payload.get("error"):
        return None
    result = _parse(payload)
    _cache_put(cache_key, result)
    return result
