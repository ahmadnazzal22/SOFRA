import os
import tempfile
from pathlib import Path

import pytest

_tmp_dir = Path(tempfile.mkdtemp())
_db_path = _tmp_dir / "whatsapp.db"

# The suite must be reproducible regardless of the developer's shell: values are
# forced, not defaulted, so a sourced .env cannot leak into assertions.
os.environ["SOFRA_WHATSAPP_ENV"] = "test"
os.environ["SOFRA_WHATSAPP_INTERNAL_TOKEN"] = "test-internal-token-1234567890"
os.environ["SOFRA_WHATSAPP_MOCK_META"] = "true"
os.environ["SOFRA_WHATSAPP_REAL_SEND_ENABLED"] = "false"
os.environ["SOFRA_WHATSAPP_PROVIDER"] = "meta"
os.environ["SOFRA_WHATSAPP_SECURITY_STRICT"] = ""
os.environ["META_WEBHOOK_VERIFY_TOKEN"] = "verify-token-123"
os.environ["META_APP_SECRET"] = "app-secret-123"
os.environ["WAHA_WEBHOOK_HMAC_KEY"] = "waha-hmac-secret-123"
os.environ["SOFRA_WHATSAPP_DB_PATH"] = str(_db_path)
os.environ["SOFRA_WHATSAPP_WORKER_ENABLED"] = "false"


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.config import Settings
    from app.main import app
    from app.storage import init_db

    settings = Settings.from_environment()
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(settings.db_path) + suffix)
        if p.exists():
            p.unlink()
    init_db(settings.db_path)
    with TestClient(app) as c:
        yield c


@pytest.fixture
def waha_client(client):
    """An app whose active provider is WAHA (the default fixture is meta)."""
    from dataclasses import replace

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.config import Settings
    from app.routes import build_router
    from app.security import RateLimiter

    settings = replace(Settings.from_environment(), provider="waha", mock_meta=True)
    app = FastAPI()
    app.include_router(build_router(settings, RateLimiter(10_000)))
    with TestClient(app) as c:
        yield c
