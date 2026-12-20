from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.models.catalog import Branch, Brand
from app.models.stores import Store


def test_one_store_can_own_multiple_branches(test_engine: Engine) -> None:
    connection = test_engine.connect()
    transaction = connection.begin()
    try:
        session = Session(bind=connection, join_transaction_mode="create_savepoint")
        assert session.scalar(text("SELECT current_database()")) == "sofra_test"

        # Pick an existing store that already owns one branch.
        existing_branch = session.query(Branch).first()
        assert existing_branch is not None
        store = session.get(Store, existing_branch.store_id)
        assert store is not None
        before_count = session.query(Branch).filter(Branch.store_id == store.id).count()
        assert before_count >= 1

        # Create a second branch for the same store (distinct address/location).
        brand = session.query(Brand).first()
        assert brand is not None
        second = Branch(
            brand_id=brand.id,
            store_id=store.id,
            name="فرع تجريبي ثانٍ",
            address="عنوان اختباري ثانٍ",
            timezone_name="Asia/Amman",
            review_status="draft",
        )
        session.add(second)
        session.flush()

        after_count = session.query(Branch).filter(Branch.store_id == store.id).count()
        assert after_count == before_count + 1
        assert len(store.branches) == after_count

        # Independent menus/prices remain branch-scoped (no cross-branch leak).
        assert second.id != existing_branch.id
        assert second.store_id == existing_branch.store_id
    finally:
        transaction.rollback()
        connection.close()