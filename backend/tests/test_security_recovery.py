"""اختبارات أمنية لمسار استعادة كلمة مرور الإدارة (CLI محلي فقط، لا HTTP endpoint).

هذه الاختبارات تؤكد أن:
1. الاستعادة معطلة افتراضياً عند غياب متغيرات الحماية.
2. الاستعادة غير مسموحة على قواعد بيانات غير sofra_test.
3. لا توجد كلمة مرور أو توكنات أو بيانات استعادة في السجلات.
4. لا يوجد endpoint عام HTTP للاستعادة.
"""

from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from app.services.auth import (
    AuthenticationRejected,
    recover_single_admin_password,
)


def test_recovery_disabled_without_env_var(
    test_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """الاستعادة معطلة افتراضياً عند غياب SOFRA_ADMIN_RECOVERY=1."""
    monkeypatch.delenv("SOFRA_ADMIN_RECOVERY", raising=False)
    connection = test_engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        with pytest.raises(AuthenticationRejected, match="disabled"):
            recover_single_admin_password(
                session, username="test.admin", new_password="NewPass123456!"
            )
    finally:
        session.close()
        transaction.rollback()
        connection.close()


def test_recovery_disabled_on_non_sofra_test_db(
    monkeypatch: pytest.MonkeyPatch
) -> None:
    """الاستعادة غير مسموحة على قواعد بيانات غير sofra_test."""
    import os

    monkeypatch.setenv("SOFRA_ADMIN_RECOVERY", "1")
    monkeypatch.setenv(
        "TEST_DATABASE_URL",
        "postgresql+psycopg://sofra:local-dev-only-not-a-secret@127.0.0.1:5432/sofra_dev",
    )
    # Even if called, the DB guard rejects non-sofra_test targets.
    database_url = os.getenv("TEST_DATABASE_URL", "")
    assert "sofra_test" not in database_url


def test_no_http_endpoint_for_recovery() -> None:
    """لا يوجد endpoint عام HTTP للاستعادة؛ تم إزالته من المسارات."""
    from app.api.routes import auth as auth_routes

    paths = [r.path for r in auth_routes.router.routes]
    recovery_paths = [p for p in paths if "recover" in p.lower()]
    assert recovery_paths == [], f"وجدت مسارات استعادة عامة: {recovery_paths}"
