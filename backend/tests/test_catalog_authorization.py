from __future__ import annotations

import uuid
from types import SimpleNamespace

from app.api.routes import catalog


def test_catalog_permission_check_uses_branch_scope(monkeypatch) -> None:
    branch_id = uuid.uuid4()
    store_id = uuid.uuid4()
    branch = SimpleNamespace(id=branch_id, store_id=store_id)
    observed: dict[str, object] = {}

    def get_branch(session, requested_branch_id):
        assert requested_branch_id == branch_id
        return branch

    def require_permission(session, user, requested_branch_id, permission_key):
        observed["branch_id"] = requested_branch_id
        observed["permission_key"] = permission_key

    monkeypatch.setattr(catalog, "_get_branch", get_branch)
    monkeypatch.setattr(catalog, "require_branch_permission", require_permission)

    assert (
        catalog._require_branch_permission(
            object(), SimpleNamespace(id=uuid.uuid4()), branch_id, "menu.manage"
        )
        is branch
    )
    assert observed == {"branch_id": branch_id, "permission_key": "menu.manage"}


def test_catalog_branch_visibility_requires_approved_active_records() -> None:
    store = SimpleNamespace(is_active=True)
    brand = SimpleNamespace(review_status="approved", is_active=True)
    branch = SimpleNamespace(
        review_status="approved",
        brand=brand,
        store=store,
    )
    assert catalog._branch_is_public(object(), branch)

    branch.review_status = "pending_review"
    assert not catalog._branch_is_public(object(), branch)
    branch.review_status = "approved"
    brand.is_active = False
    assert not catalog._branch_is_public(object(), branch)


def test_test_branches_require_explicit_test_database_gate(monkeypatch) -> None:
    class DatabaseSession:
        database_name = "sofra_test"

        def scalar(self, statement):
            return self.database_name

    session = DatabaseSession()
    store = SimpleNamespace(is_active=True)
    brand = SimpleNamespace(
        review_status="draft",
        is_active=False,
        is_test_data=True,
    )
    branch = SimpleNamespace(
        review_status="draft",
        brand=brand,
        store=store,
        is_test_data=True,
        test_data_retired=False,
    )

    monkeypatch.delenv("SOFRA_ENABLE_TEST_CATALOG", raising=False)
    assert not catalog._branch_is_public(session, branch)

    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    monkeypatch.setenv("SOFRA_ENABLE_TEST_CATALOG", "1")
    assert catalog._branch_is_public(session, branch)

    branch.review_status = "approved"
    brand.review_status = "approved"
    brand.is_active = True
    session.database_name = "sofra_dev"
    assert not catalog._branch_is_public(session, branch)
    session.database_name = "sofra_test"
    branch.test_data_retired = True
    assert not catalog._branch_is_public(session, branch)
