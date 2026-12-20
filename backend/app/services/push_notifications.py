"""Push notification abstraction.

Supports a pluggable provider. The default is a no-op/mock provider so the
system works locally without Firebase. To enable FCM, install ``firebase-admin``
and configure ``FCM_SERVICE_ACCOUNT_JSON`` (path) or set ``FCM_ENABLED=1`` with
credentials; a real provider can be registered via ``register_provider``.

This module never stores credentials in the repository.
"""
from __future__ import annotations

import logging
import os
from typing import Any, Protocol

logger = logging.getLogger(__name__)


class PushProvider(Protocol):
    def send(self, *, tokens: list[str],
        title: str, body: str, data: dict[str, Any] | None = None) -> dict[str, Any]: ...


class MockPushProvider:
    """Records sends in memory; used for local tests and when FCM is disabled."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    def send(self, *, tokens, title, body, data=None):
        record = {"tokens": list(tokens), "title": title, "body": body, "data": data or {}}
        self.sent.append(record)
        logger.info("mock push sent to %d tokens: %s", len(tokens), title)
        return {"success": len(tokens), "failure": 0, "provider": "mock"}


class FCMProvider:
    """FCM provider stub. Requires firebase-admin (optional dependency)."""

    def __init__(self, service_account_path: str):
        try:
            import firebase_admin
            from firebase_admin import credentials, messaging
        except ImportError as exc:
            raise RuntimeError("firebase-admin is not installed") from exc
        if not firebase_admin._apps:
            cred = credentials.Certificate(service_account_path)
            firebase_admin.initialize_app(cred)
        self._messaging = messaging

    def send(self, *, tokens, title, body, data=None):
        payload = {k: str(v) for k, v in (data or {}).items()}
        notification = self._messaging.Notification(title=title, body=body)
        if hasattr(self._messaging, "send_each_for_multicast"):
            message = self._messaging.MulticastMessage(
                notification=notification,
                data=payload,
                tokens=tokens,
            )
            resp = self._messaging.send_each_for_multicast(message)
            return {
                "success": getattr(resp, "success_count", sum(1 for r in resp.responses if r.success)),
                "failure": getattr(resp, "failure_count", sum(1 for r in resp.responses if not r.success)),
                "provider": "fcm",
            }
        if hasattr(self._messaging, "MulticastMessage") and hasattr(self._messaging, "send_multicast"):
            message = self._messaging.MulticastMessage(
                notification=notification,
                data=payload,
                tokens=tokens,
            )
            resp = self._messaging.send_multicast(message)
            return {"success": resp.success_count, "failure": resp.failure_count, "provider": "fcm"}
        # Last-resort fallback for very old SDKs.
        success = 0
        failure = 0
        for token in tokens:
            try:
                self._messaging.send(
                    self._messaging.Message(
                        notification=notification,
                        data=payload,
                        token=token,
                    )
                )
                success += 1
            except Exception:
                failure += 1
        return {"success": success, "failure": failure, "provider": "fcm"}


_provider: PushProvider = MockPushProvider()


def register_provider(provider: PushProvider) -> None:
    global _provider
    _provider = provider


def get_provider() -> PushProvider:
    return _provider


def send_push(*, tokens: list[str], title: str, body: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
    if not tokens:
        return {"success": 0, "failure": 0, "provider": "none"}
    try:
        return get_provider().send(tokens=tokens, title=title, body=body, data=data)
    except Exception as exc:  # fail-closed: never crash caller
        logger.warning("push send failed: %s", exc)
        return {"success": 0, "failure": len(tokens), "error": str(exc)}


def _fcm_service_account_path() -> str | None:
    path = (os.getenv("FCM_SERVICE_ACCOUNT_JSON") or os.getenv("FCM_SERVICE_ACCOUNT_PATH") or "").strip()
    if not path:
        return None
    if not os.path.isfile(path):
        logger.warning("FCM service account file not found: %s", path)
        return None
    return path


def configure_fcm_from_environment() -> bool:
    """Register a real FCM provider when credentials are available.

    Returns True when FCM is activated. This never raises for missing
    credentials; callers can use the returned flag for diagnostics.
    """
    if (os.getenv("FCM_ENABLED", "").strip().lower() not in {"1", "true", "yes"}):
        path = _fcm_service_account_path()
        if path is None:
            return False
    else:
        path = _fcm_service_account_path()
        if path is None:
            logger.warning("FCM_ENABLED is set but no service account file was found.")
            return False
    try:
        register_provider(FCMProvider(path))
    except Exception as exc:  # fail-closed
        logger.warning("FCM provider could not be initialised: %s", exc)
        return False
    logger.info("FCM push provider registered.")
    return True
