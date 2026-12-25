from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import Settings
from app.logging import configure_logging
from app.routes import build_router
from app.security import RateLimiter
from app.storage import init_db
from app.worker import Worker

settings = Settings.from_environment()
configure_logging(settings.log_level)
init_db(settings.db_path)

worker: Worker | None = None
rate_limiter = RateLimiter(settings.rate_limit_per_minute)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global worker
    if settings.provider_name == "waha":
        from app.waha_client import WahaClient

        provider_client = WahaClient(settings)
    else:
        from app.meta_client import MetaClient

        provider_client = MetaClient(settings)
    worker = Worker(settings, provider_client)
    # Seed default templates if none exist.
    try:
        from app.storage import list_templates, upsert_template
        from app.templates_seed import DEFAULT_TEMPLATES

        if not list_templates(settings.db_path):
            for template in DEFAULT_TEMPLATES:
                upsert_template(settings.db_path, template)
    except Exception as exc:  # pragma: no cover - defensive  # noqa: BLE001
        logging.getLogger(__name__).warning("template seed failed: %s", exc)
    worker.start()
    yield
    if worker is not None:
        worker.stop()


app = FastAPI(title="SOFRA WhatsApp Server", lifespan=lifespan)
app.include_router(build_router(settings, rate_limiter))


def main() -> None:
    import uvicorn

    uvicorn.run("app.main:app", host=settings.host, port=settings.port)


if __name__ == "__main__":
    main()