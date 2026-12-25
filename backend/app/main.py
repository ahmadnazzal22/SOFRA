from fastapi import FastAPI, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.routes.admin import router as admin_router
from app.api.routes.assistant import (
    capabilities_router as assistant_capabilities_router,
)
from app.api.routes.assistant import router as assistant_router
from app.api.routes.auth import router as auth_router
from app.api.routes.catalog import router as catalog_router
from app.api.routes.deliveries import router as deliveries_router
from app.api.routes.orders import router as orders_router
from app.api.routes.payments import router as payments_router
from app.api.routes.partner import router as partner_router
from app.core.config import get_cors_allowed_origins
from app.db.session import get_engine
from app.services.assistant_provider import configure_assistant_model_adapter

app = FastAPI(title="SOFRA API", version="0.1.0")
configure_assistant_model_adapter(app)

# The partner dashboard is a client-rendered SPA on a different origin, so the
# browser needs CORS. Origins are configurable via CORS_ALLOWED_ORIGINS and the
# default is local development only.
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_cors_allowed_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "Idempotency-Key",
        "X-Expected-Order-Total",
        "Signature",
    ],
)

@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    """Attach the baseline hardening headers to every response.

    The API is consumed by a separate SPA origin, so cross-origin resource
    sharing stays explicit rather than being locked down; everything else is
    the conservative default (no MIME sniffing, no framing, no referrer leak,
    and HSTS as soon as the connection is HTTPS).
    """

    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Cross-Origin-Resource-Policy", "cross-origin")
    forwarded_proto = request.headers.get("x-forwarded-proto", "")
    if request.url.scheme == "https" or forwarded_proto == "https":
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
        )
    if _is_private_response(request):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


#: Path prefixes whose responses are per-user and must never be stored by a
#: browser, proxy or CDN. Everything else is public catalogue data.
_PRIVATE_PATH_PREFIXES = (
    "/auth",
    "/orders",
    "/customer",
    "/partner",
    "/admin",
    "/staff",
)


def _is_private_response(request: Request) -> bool:
    """True when the response could contain per-user data."""

    if "authorization" in request.headers:
        return True
    path = request.url.path
    # Match a whole path segment: "/auth" and "/auth/login" are private, while
    # an unrelated "/authorization-notes" is not swept in by a bare prefix.
    return any(
        path == prefix or path.startswith(f"{prefix}/")
        for prefix in _PRIVATE_PATH_PREFIXES
    )


app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(catalog_router)
app.include_router(orders_router)
app.include_router(payments_router)
app.include_router(deliveries_router)
app.include_router(partner_router)
app.include_router(assistant_router)
app.include_router(assistant_capabilities_router)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """Return validation errors without echoing submitted values.

    FastAPI's default handler includes the offending ``input`` (and ``ctx``)
    for every field. On ``/auth/*`` that echoes passwords, OTP codes and
    refresh tokens back to the caller and into any error log, so the values are
    stripped: only the location, a stable error type and the message survive.
    """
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


@app.get("/health")
def health():
    """Liveness only: the process is running and can answer HTTP."""
    return {"status": "ok"}


def _database_is_reachable() -> bool:
    """Return whether a real ``SELECT 1`` succeeds on the application engine."""
    try:
        with get_engine().connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001 - any failure means "not ready"
        return False
    return True


@app.get("/readyz")
def readiness(response: Response) -> dict[str, str]:
    """Readiness: can this instance actually serve a request right now?

    ``/health`` answers "the process is up", which a load balancer must not use
    to route traffic: the API cannot serve a single endpoint without PostgreSQL.
    This probe performs a real round trip and returns 503 when it fails, so a
    restarting or partitioned instance is removed from rotation instead of
    returning 500s. It never echoes the connection string or driver error text.
    """
    if not _database_is_reachable():
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "unavailable", "database": "unreachable"}
    return {"status": "ok", "database": "ok"}
