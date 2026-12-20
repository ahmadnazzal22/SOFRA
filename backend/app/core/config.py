import os
import re

from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError


def _sanitize_database_url(value: str) -> str:
    """Remove surrounding whitespace and quotes from a database URL.

    This handles common misconfigurations where the URL is wrapped in quotes
    or has leading/trailing whitespace, without modifying the password or
    other sensitive components.
    """
    sanitized = value.strip()

    if (sanitized.startswith('"') and sanitized.endswith('"')) or (
        sanitized.startswith("'") and sanitized.endswith("'")
    ):
        sanitized = sanitized[1:-1].strip()

    return sanitized


def _classify_url_error(value: str, variable_name: str) -> str:
    """Classify the type of URL error without exposing secrets.

    Returns a safe diagnostic string: 'quoted', 'whitespace', 'invalid_scheme',
    'unsupported_driver', 'wrong_database', or 'unknown'.

    The 'wrong_database' diagnostic is only returned for TEST_DATABASE_URL;
    DATABASE_URL is not validated against the test database name here.
    """
    original = value
    sanitized = _sanitize_database_url(value)

    if sanitized != original:
        if (original.strip().startswith('"') and original.strip().endswith('"')) or (
            original.strip().startswith("'") and original.strip().endswith("'")
        ):
            return "quoted"
        return "whitespace"

    try:
        url = make_url(sanitized)
    except ArgumentError:
        return "invalid_scheme"

    if url.drivername not in {"postgresql", "postgresql+psycopg"}:
        return "unsupported_driver"

    # Only validate database name for TEST_DATABASE_URL
    if variable_name == "TEST_DATABASE_URL":
        expected_name = os.getenv("SOFRA_TEST_DATABASE_NAME", "sofra_test").strip()
        if url.database != expected_name:
            return "wrong_database"

    return "unknown"


def _database_url_from_environment(variable_name: str) -> URL:
    value = os.getenv(variable_name)
    if not value:
        raise RuntimeError(f"{variable_name} must be set.")

    sanitized = _sanitize_database_url(value)

    try:
        url = make_url(sanitized)
    except ArgumentError:
        error_type = _classify_url_error(value, variable_name)
        raise RuntimeError(
            f"{variable_name} is not a valid database URL (diagnostic: {error_type})."
        ) from None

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


def _verify_neon_connection(url: URL) -> bool:
    """Verify that a URL points to the approved Neon test database.

    This checks the connection parameters (not secrets) against the known
    Neon project/branch identifiers. Requires a live connection to query
    the GUCs set by Neon (neon.project_id, neon.branch_id).
    """
    from sqlalchemy import create_engine, event, text

    from app.db.session import _get_search_path

    def _set_search_path(dbapi_connection, connection_record):
        search_path = _get_search_path()
        cursor = dbapi_connection.cursor()
        cursor.execute(f"SET search_path TO {search_path}")
        cursor.close()

    engine = create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 10})
    event.listen(engine, "connect", _set_search_path)
    try:
        with engine.connect() as conn:
            project_id = conn.execute(text("SHOW neon.project_id")).scalar()
            branch_id = conn.execute(text("SHOW neon.branch_id")).scalar()
            current_user = conn.execute(text("SELECT current_user")).scalar()
            current_db = conn.execute(text("SELECT current_database()")).scalar()
            schema = os.getenv("SOFRA_DB_SCHEMA", "sofra_core")
            schema_exists = conn.execute(
                text(
                    "SELECT EXISTS (SELECT 1 FROM information_schema.schemata WHERE schema_name = :s)"
                ),
                {"s": schema},
            ).scalar()

            if project_id != "shiny-haze-64305107":
                return False
            if branch_id != "br-dark-cloud-belnx5ue":
                return False
            if current_user != "sofra_test_owner":
                return False
            if current_db != "sofra_test":
                return False
            if schema != "sofra_core":
                return False
            if not schema_exists:
                return False
            return True
    except Exception:
        return False
    finally:
        engine.dispose()


def get_test_database_url() -> URL:
    fallback_enabled = (
        os.getenv("SOFRA_TEST_DATABASE_URL_FALLBACK", "").strip().lower() == "1"
    )

    try:
        url = _database_url_from_environment("TEST_DATABASE_URL")
        expected_name = get_expected_test_database_name()
        if url.database != expected_name:
            raise RuntimeError(
                f"TEST_DATABASE_URL must target '{expected_name}'; refusing to run tests."
            )
        return url
    except RuntimeError as exc:
        if not fallback_enabled:
            raise

        diagnostic = _classify_url_error(os.getenv("TEST_DATABASE_URL", ""), "TEST_DATABASE_URL")
        if diagnostic not in {"quoted", "whitespace"}:
            raise RuntimeError(
                f"TEST_DATABASE_URL fallback blocked: diagnostic '{diagnostic}' not eligible."
            ) from exc

        db_url = _database_url_from_environment("DATABASE_URL")
        expected_name = get_expected_test_database_name()
        if db_url.database != expected_name:
            raise RuntimeError(
                f"DATABASE_URL must target '{expected_name}' for fallback; refusing."
            ) from exc

        if not _verify_neon_connection(db_url):
            raise RuntimeError(
                "DATABASE_URL fallback verification failed: Neon project/branch/user/schema mismatch."
            ) from exc

        return db_url
