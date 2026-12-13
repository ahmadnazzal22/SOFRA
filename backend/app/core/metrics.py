"""Prometheus metrics for SOFRA.

Only low-cardinality labels are used: HTTP method, route template and status
code.  Request paths are never used as labels to avoid unbounded cardinality.
"""

from __future__ import annotations

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)

HTTP_REQUESTS_TOTAL = Counter(
    "sofra_http_requests_total",
    "Total HTTP requests handled by the SOFRA API.",
    ["method", "route", "status_code"],
)

HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "sofra_http_request_duration_seconds",
    "HTTP request duration in seconds.",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
)

# 1 when the API can reach its database, 0 when readiness fails.  Scraped from
# this process, so a database outage is visible even while the API still serves
# its own health endpoint.
READY_STATE = Gauge(
    "sofra_ready",
    "1 when the SOFRA API reports readiness, 0 otherwise.",
)

def metrics_content_type() -> str:
    return CONTENT_TYPE_LATEST

def render_metrics() -> bytes:
    return generate_latest()