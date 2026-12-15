import os

from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError


def _database_url_from_environment(variable_name: str) -> URL:
    value = os.getenv(variable_name)
    if not value:
        raise RuntimeError(f"{variable_name} must be set.")

    try:
        url = make_url(value)
    except ArgumentError:
        raise RuntimeError(f"{variable_name} is not a valid database URL.") from None

    if url.drivername not in {"postgresql", "postgresql+psycopg"}:
        raise RuntimeError(f"{variable_name} must use PostgreSQL with Psycopg 3.")

    return url.set(drivername="postgresql+psycopg")


def get_database_url() -> URL:
    return _database_url_from_environment("DATABASE_URL")


def get_delivery_tracking_mode() -> str:
    """Resolve the delivery tracking operating mode.

    ``SOFRA_DELIVERY_TRACKING`` may be ``disabled``, ``test``, ``live`` or
    ``auto`` (the default). ``auto`` keeps the historical behaviour: tracking is
    available in the test environment and disabled everywhere else, so no
    deployment silently starts exposing live courier tracking. ``live`` is wired
    and validated but refuses test orders, which is all the project produces
    today; enabling real production tracking therefore still requires an owner
    decision and a migration that lifts the test-only order constraint.
    """
    raw = (os.getenv("SOFRA_DELIVERY_TRACKING") or "auto").strip().lower()
    if raw in {"disabled", "test", "live"}:
        return raw
    if raw != "auto":
        # Unknown values fail closed rather than being interpreted loosely.
        return "disabled"
    if os.getenv("SOFRA_ENVIRONMENT") == "test" or os.getenv("SOFRA_TESTING") == "1":
        return "test"
    return "disabled"


def get_delivery_address_tolerance_m() -> int | None:
    """Approved hand-over tolerance around the customer's address, in metres.

    There is no approved radius in the product, so the default is *unset*, and
    an unset or malformed value is reported as ``None``: the server then says
    the proximity is ``unknown`` instead of inventing a tolerance. An operator
    may configure ``SOFRA_DELIVERY_ADDRESS_TOLERANCE_M`` once that policy is
    approved; nothing else changes.
    """
    raw = (os.getenv("SOFRA_DELIVERY_ADDRESS_TOLERANCE_M") or "").strip()
    if not raw:
        return None
    try:
        value = int(raw)
    except ValueError:
        return None
    if value <= 0:
        return None
    return min(value, 100_000)


def get_expected_test_database_name() -> str:
    """Name of the isolated test database this deployment may use.

    Configured by the operator via ``SOFRA_TEST_DATABASE_NAME`` (default
    ``sofra_test``). Local/ephemeral test databases keep the canonical
    ``sofra_test`` / ``sofra_test_<suffix>`` names; a hosted test database
    whose name differs (e.g. Neon ``neondb``) is accepted by the orders
    guard only together with the project/branch pinning enforced in
    ``app.services.orders``.
    """
    return (os.getenv("SOFRA_TEST_DATABASE_NAME") or "sofra_test").strip()


def get_test_database_url() -> URL:
    url = _database_url_from_environment("TEST_DATABASE_URL")
    expected_name = get_expected_test_database_name()
    if url.database != expected_name:
        raise RuntimeError(
            f"TEST_DATABASE_URL must target '{expected_name}'; refusing to run tests."
        )
    return url
