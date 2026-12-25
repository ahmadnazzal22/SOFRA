from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError as exc:
        raise RuntimeError(f"{name} must be an integer.") from exc


@dataclass(frozen=True)
class Settings:
    env: str
    host: str
    port: int
    log_level: str
    db_path: Path
    internal_token: str
    backend_base_url: str
    backend_token: str
    provider: str
    graph_api_version: str
    graph_api_base_url: str
    meta_access_token: str
    meta_phone_number_id: str
    meta_waba_id: str
    meta_app_secret: str
    meta_webhook_verify_token: str
    waha_base_url: str
    waha_api_key: str
    waha_session: str
    waha_webhook_hmac_key: str
    waha_timeout_seconds: float
    mock_meta: bool
    real_send_enabled: bool
    rate_limit_per_minute: int
    worker_enabled: bool
    worker_poll_seconds: float
    max_attempts: int

    @property
    def meta_configured(self) -> bool:
        return bool(self.meta_access_token and self.meta_phone_number_id)

    @property
    def waha_configured(self) -> bool:
        return bool(self.waha_base_url and self.waha_api_key)

    @property
    def provider_name(self) -> str:
        value = (self.provider or "meta").strip().lower()
        return value if value in {"meta", "waha"} else "meta"

    @classmethod
    def from_environment(cls) -> Settings:
        db_path = Path(_env("SOFRA_WHATSAPP_DB_PATH", "./data/whatsapp.db"))
        return cls(
            env=_env("SOFRA_WHATSAPP_ENV", "development"),
            host=_env("SOFRA_WHATSAPP_HOST", "127.0.0.1"),
            port=_int("SOFRA_WHATSAPP_PORT", 8090),
            log_level=_env("SOFRA_WHATSAPP_LOG_LEVEL", "INFO").upper(),
            db_path=db_path,
            internal_token=_env("SOFRA_WHATSAPP_INTERNAL_TOKEN", ""),
            backend_base_url=_env("SOFRA_WHATSAPP_BACKEND_BASE_URL", "").rstrip("/"),
            backend_token=_env("SOFRA_WHATSAPP_BACKEND_TOKEN", ""),
            provider=_env("SOFRA_WHATSAPP_PROVIDER", "meta"),
            graph_api_version=_env("META_GRAPH_API_VERSION", "v21.0"),
            graph_api_base_url=_env("META_GRAPH_API_BASE_URL", "https://graph.facebook.com").rstrip("/"),
            meta_access_token=_env("META_ACCESS_TOKEN", ""),
            meta_phone_number_id=_env("META_PHONE_NUMBER_ID", ""),
            meta_waba_id=_env("META_WABA_ID", ""),
            meta_app_secret=_env("META_APP_SECRET", ""),
            meta_webhook_verify_token=_env("META_WEBHOOK_VERIFY_TOKEN", ""),
            waha_base_url=_env("WAHA_BASE_URL", "").rstrip("/"),
            waha_api_key=_env("WAHA_API_KEY", ""),
            waha_session=_env("WAHA_SESSION", "default"),
            waha_webhook_hmac_key=_env("WAHA_WEBHOOK_HMAC_KEY", ""),
            waha_timeout_seconds=float(_int("WAHA_TIMEOUT_SECONDS", 20)),
            mock_meta=_bool("SOFRA_WHATSAPP_MOCK_META", True),
            real_send_enabled=_bool("SOFRA_WHATSAPP_REAL_SEND_ENABLED", False),
            rate_limit_per_minute=_int("SOFRA_WHATSAPP_RATE_LIMIT_PER_MINUTE", 60),
            worker_enabled=_bool("SOFRA_WHATSAPP_WORKER_ENABLED", True),
            worker_poll_seconds=float(_int("SOFRA_WHATSAPP_WORKER_POLL_SECONDS", 1)),
            max_attempts=_int("SOFRA_WHATSAPP_MAX_ATTEMPTS", 5),
        )