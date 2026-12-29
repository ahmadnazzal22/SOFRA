from __future__ import annotations

import logging
import os
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from sqlalchemy import text

from app.api.routes.admin import router as admin_router
from app.api.routes.assistant import (
    capabilities_router as assistant_capabilities_router,
)
from app.api.routes.assistant import router as assistant_router
from app.api.routes.assistant_memory import router as assistant_memory_router
from app.api.routes.assistant_voice import router as assistant_voice_router
from app.api.routes.auth import router as auth_router
from app.api.routes.catalog import router as catalog_router
from app.api.routes.courier_ops import router as courier_ops_router
from app.api.routes.delivery_exceptions import (
    admin_router as delivery_exceptions_admin_router,
)
from app.api.routes.delivery_exceptions import router as delivery_exceptions_router
from app.api.routes.delivery_pricing import admin_router as delivery_admin_router
from app.api.routes.delivery_pricing import router as delivery_pricing_router
from app.api.routes.delivery_tracking import (
    router as delivery_tracking_router,
)
from app.api.routes.finance import router as finance_router
from app.api.routes.geocoding import router as geocoding_router
from app.api.routes.loyalty import admin_router as loyalty_admin_router
from app.api.routes.loyalty import router as loyalty_router
from app.api.routes.notifications import router as notifications_router
from app.api.routes.whatsapp_bridge import router as whatsapp_bridge_router
from app.api.routes.whatsapp_bridge_admin import router as whatsapp_bridge_admin_router
from app.api.routes.orders import router as orders_router
from app.api.routes.partner import router as partner_router
from app.api.routes.partner_delivery import router as partner_delivery_router
from app.api.routes.promotions import admin_router as promotions_admin_router
from app.api.routes.promotions import router as promotions_router
from app.core.backup_metrics import register_backup_metrics
from app.core.logging import (
    CORRELATION_ID,
    REQUEST_ID,
    configure_logging,
)
from app.core.metrics import (
    HTTP_REQUEST_DURATION_SECONDS,
    HTTP_REQUESTS_TOTAL,
    READY_STATE,
    metrics_content_type,
    render_metrics,
)
from app.core.security_settings import enforce_security_settings
from app.db.session import get_database_url
from app.services import notification_outbox, otp_reconciliation
from app.services.assistant_provider import configure_assistant_model_adapter
from app.services.finance import reconciliation_scheduler
from app.services.finance.policy import (
    AuthorizationError as FinanceAuthorizationError,
)
from app.services.finance.policy import (
    Conflict as FinanceConflict,
)
from app.services.finance.policy import (
    FinanceError,
    PolicyRequired,
)
from app.services.finance.policy import (
    InvalidState as FinanceInvalidState,
)
from app.services.finance.policy import (
    NotFound as FinanceNotFound,
)
from app.services.money import MoneyError
from app.services.ollama_autostart import ensure_ollama_running
from app.services.payments import PaymentProviderError, PaymentProviderNotConfigured
from app.services.push_notifications import configure_fcm_from_environment
from app.services.whatsapp_outbox import start_worker, stop_worker

configure_logging()


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Fail closed only where it matters (production or an explicit opt-in);
    # development and tests get a warning so local work is never blocked.
    enforce_security_settings()
    start_worker()
    notification_outbox.start_worker()
    # Off unless WAHA is enabled; polls provider acknowledgements by message id.
    otp_reconciliation.start_worker()
    # Off unless SOFRA_RECONCILIATION_SCHEDULER_ENABLED is truthy; the thread
    # lives only for this process, so no deployment is scheduled by upgrading.
    reconciliation_scheduler.start_worker()
    configure_fcm_from_environment()
    # Best-effort: keep the local Ollama assistant available after reboot/restart.
    ensure_ollama_running()
    yield
    reconciliation_scheduler.stop_worker()
    otp_reconciliation.stop_worker()
    notification_outbox.stop_worker()
    stop_worker()


app = FastAPI(lifespan=lifespan)


def _cors_origins() -> list[str]:
    """Exact browser origins allowed cross-origin (comma-separated env).

    Empty by default: the browser normally talks only to the same-origin
    Next.js BFF, so no CORS headers are emitted. Wildcards are ignored.
    """
    raw = os.getenv("SOFRA_CORS_ORIGINS", "")
    return [o.strip() for o in raw.split(",") if o.strip() and o.strip() != "*"]


_cors_origins_list = _cors_origins()
if _cors_origins_list:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )


@app.middleware("http")
async def request_context_and_metrics(request: Request, call_next):
    request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
    correlation_id = request.headers.get("x-correlation-id") or request_id
    request_token = REQUEST_ID.set(request_id)
    correlation_token = CORRELATION_ID.set(correlation_id)
    started = time.perf_counter()
    route = request.url.path
    try:
        response = await call_next(request)
    finally:
        duration = time.perf_counter() - started
        # FastAPI/Starlette populates request.scope["route"] after routing.
        route_obj = request.scope.get("route")
        route = getattr(route_obj, "path", route)
        status_code = getattr(locals().get("response", None), "status_code", 500)
        HTTP_REQUESTS_TOTAL.labels(
            method=request.method, route=route, status_code=str(status_code)
        ).inc()
        HTTP_REQUEST_DURATION_SECONDS.labels(
            method=request.method, route=route
        ).observe(duration)
        REQUEST_ID.reset(request_token)
        CORRELATION_ID.reset(correlation_token)
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Correlation-ID"] = correlation_id
    return response


@app.middleware("http")
async def api_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault(
        "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
    )
    return response


configure_assistant_model_adapter(app)
app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(catalog_router)
app.include_router(orders_router)
app.include_router(notifications_router)
app.include_router(whatsapp_bridge_router)
app.include_router(whatsapp_bridge_admin_router)
app.include_router(promotions_router)
app.include_router(promotions_admin_router)
app.include_router(delivery_pricing_router)
app.include_router(delivery_admin_router)
app.include_router(loyalty_router)
app.include_router(loyalty_admin_router)
app.include_router(assistant_router)
app.include_router(assistant_capabilities_router)
app.include_router(assistant_memory_router)
app.include_router(assistant_voice_router)
app.include_router(geocoding_router)
app.include_router(finance_router)
app.include_router(delivery_tracking_router)
app.include_router(delivery_exceptions_router)
app.include_router(delivery_exceptions_admin_router)
app.include_router(courier_ops_router)
app.include_router(partner_router)
app.include_router(partner_delivery_router)


@app.exception_handler(FinanceNotFound)
async def finance_not_found_handler(
    request: Request, exc: FinanceNotFound
) -> JSONResponse:
    del request
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(FinanceConflict)
@app.exception_handler(FinanceInvalidState)
async def finance_conflict_handler(request: Request, exc: FinanceError) -> JSONResponse:
    del request
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(FinanceAuthorizationError)
async def finance_authorization_handler(
    request: Request, exc: FinanceAuthorizationError
) -> JSONResponse:
    del request
    return JSONResponse(status_code=403, content={"detail": str(exc)})


@app.exception_handler(PaymentProviderNotConfigured)
async def payment_provider_unconfigured_handler(
    request: Request, exc: PaymentProviderNotConfigured
) -> JSONResponse:
    del request
    return JSONResponse(
        status_code=503,
        content={"detail": "No payment provider is configured for this operation."},
    )


@app.exception_handler(PaymentProviderError)
async def payment_provider_error_handler(
    request: Request, exc: PaymentProviderError
) -> JSONResponse:
    del request
    # Provider text can echo credentials, so only a stable message is returned.
    return JSONResponse(
        status_code=502,
        content={"detail": "The payment provider could not confirm the operation."},
    )


@app.exception_handler(PolicyRequired)
@app.exception_handler(MoneyError)
async def finance_policy_error_handler(
    request: Request, exc: Exception
) -> JSONResponse:
    del request
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(RequestValidationError)
async def validation_error_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    del request
    errors = [
        {
            "type": error.get("type"),
            "loc": error.get("loc"),
            "msg": error.get("msg"),
        }
        for error in exc.errors()
    ]
    return JSONResponse(status_code=422, content={"detail": errors})


# Backup status is read from the textfile collector directory when configured.
register_backup_metrics()


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/ready")
def ready():
    """Readiness probe: verifies the database that API requests use can be reached.

    In test environment (SOFRA_ENVIRONMENT=test), API requests route to
    TEST_DATABASE_URL via get_test_session_factory(). In production, they use
    DATABASE_URL via get_session_factory(). This probe mirrors that logic.
    """
    if os.getenv("SOFRA_TESTING") == "1":
        READY_STATE.set(1)
        return {"status": "ready", "database": "skipped_in_tests"}

    # Import lazily so tests that disable the application DB are unaffected.
    from sqlalchemy import create_engine

    # Determine which database URL the API actually uses and verify connectivity.
    # Configuration errors (invalid URL, wrong database, etc.) return 503.
    try:
        use_test_db = os.getenv("SOFRA_ENVIRONMENT") == "test"
        if use_test_db:
            from app.core.config import get_test_database_url

            url = get_test_database_url()
            db_label = "test_database"
        else:
            url = get_database_url()
            db_label = "database"
    except RuntimeError as exc:
        # Configuration error (invalid URL format, wrong database name, etc.)
        READY_STATE.set(0)
        logging.getLogger(__name__).warning(
            "readiness configuration error: %s",
            type(exc).__name__,
        )
        return JSONResponse(
            status_code=503,
            content={"status": "not_ready", "database": "misconfigured"},
        )

    # Pass the SQLAlchemy URL object directly: str(url) masks the password
    # ("***"), which breaks PostgreSQL authentication with psycopg 3.
    from sqlalchemy import event, exc

    from app.db.session import _get_search_path

    def _set_search_path(dbapi_connection, connection_record):
        search_path = _get_search_path()
        cursor = dbapi_connection.cursor()
        cursor.execute(f"SET search_path TO {search_path}")
        cursor.close()

    engine = create_engine(
        url, pool_pre_ping=True, connect_args={"connect_timeout": 3}
    )
    try:
        event.listen(engine, "connect", _set_search_path)
    except exc.InvalidRequestError:
        # Fake/mock engines in tests do not support SQLAlchemy events.
        pass
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        READY_STATE.set(1)
        return {"status": "ready", db_label: "ok"}
    except Exception as exc:  # pragma: no cover - depends on environment
        READY_STATE.set(0)
        logging.getLogger(__name__).warning(
            "readiness connection failed: %s",
            type(exc).__name__,
        )
        # The driver message can name internal hosts; the probe reports state only.
        return JSONResponse(
            status_code=503, content={"status": "not_ready", db_label: "unreachable"}
        )
    finally:
        engine.dispose()


@app.get("/metrics")
def metrics():
    return PlainTextResponse(
        render_metrics().decode("utf-8"), media_type=metrics_content_type()
    )