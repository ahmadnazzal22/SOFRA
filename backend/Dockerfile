# SOFRA backend image (M10).
#
# Production notes:
# - Runtime dependencies are resolved exactly from the checked-in uv.lock.
# - The application runs as an unprivileged user (sofra).
# - --reload is intentionally absent; local development enables it through
#   the development compose configuration.
# - Secrets are injected at run time and are never baked into the image.

FROM python:3.14-slim

COPY --from=ghcr.io/astral-sh/uv:0.12.15 /uv /uvx /usr/local/bin/

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH" \
    PYTHONPATH="/app" \
    UV_LINK_MODE=copy

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

COPY app ./app
RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin sofra \
    && mkdir -p /app/data/proofs \
    && chown -R sofra:sofra /app/data

COPY --chown=sofra:sofra alembic.ini ./
COPY --chown=sofra:sofra migrations ./migrations

USER sofra

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3).status == 200 else 1)"

# Do NOT enable uvicorn's ProxyHeadersMiddleware: it rewrites scope["client"]
# before the application's own trusted-proxy boundary can inspect the raw peer.
# Configure AUTH_TRUSTED_PROXY_IPS instead so X-Forwarded-For is honoured only
# from an explicitly trusted proxy (see app/core/client_ip.py).
# Bootstrap: run Alembic migrations against the approved test database,
# then start Uvicorn. Secrets are injected at run time and never baked in.
CMD ["sh", "-c", "python -m app.db.run_migrations && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
