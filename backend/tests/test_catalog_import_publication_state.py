"""An import must never undo a publication decision.

The importer writes an unpublished draft on purpose, and an operator publishes it
later through the review endpoints. Before these tests existed, a second import
of a changed source also rewrote ``review_status``/``is_active`` from the
dataset's draft defaults, silently unpublishing a live catalog and deactivating
menus an operator had turned on. These tests pin the ownership split at the
writer level, where the regression would appear.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.services.catalog_import import writer as writer_module
from app.services.catalog_import.service import _assert_no_imported_rows_lost
from app.services.catalog_import.writer import CatalogImportError, SqlCatalogWriter
from app.services.catalog_ingestion.plan import _changed

STORE_ID = uuid.uuid4()

PUBLICATION_FIELDS = {
    "brand": ("review_status", "is_active"),
    "branch": ("review_status", "data_verification_status"),
    "menu": ("is_active",),
}


def _writer(session=None) -> SqlCatalogWriter:
    return SqlCatalogWriter(session=session, store_id=STORE_ID)


def test_publication_decisions_are_not_source_owned_on_update() -> None:
    for entity, fields in PUBLICATION_FIELDS.items():
        owned = writer_module._SOURCE_OWNED_FIELDS[entity]
        for field_name in fields:
            assert field_name not in owned, (
                f"{entity}.{field_name} must not be rewritten by a re-import"
            )
            assert field_name in writer_module._CREATE_ONLY_FIELDS[entity]


def test_reimport_keeps_an_approved_brand_approved() -> None:
    brand = SimpleNamespace(
        name="اسم قديم",
        name_en=None,
        review_status="approved",
        is_active=True,
        manually_edited_at=None,
    )

    _writer()._update(
        "brand",
        brand,
        {"name": "اسم جديد", "review_status": "pending_review", "is_active": False},
    )

    assert brand.name == "اسم جديد"
    assert brand.review_status == "approved"
    assert brand.is_active is True


def test_reimport_keeps_an_approved_branch_verified_and_located() -> None:
    branch = SimpleNamespace(
        name="فرع",
        address="شارع المدينة المنورة 236",
        city="عمّان",
        district="تلاع العلي",
        timezone_name="Asia/Amman",
        review_status="approved",
        data_verification_status="verified",
        location=object(),
        manually_edited_at=None,
    )

    _writer()._update(
        "branch",
        branch,
        {
            "name": "فرع",
            "address": None,
            "city": None,
            "district": None,
            "timezone_name": "Asia/Amman",
            "review_status": "draft",
            "data_verification_status": "unverified",
        },
    )

    assert branch.review_status == "approved"
    assert branch.data_verification_status == "verified"
    # A null in the source must not erase an operator-supplied address.
    assert branch.address == "شارع المدينة المنورة 236"
    assert branch.city == "عمّان"
    assert branch.district == "تلاع العلي"


def test_reimport_keeps_an_activated_menu_active() -> None:
    menu = SimpleNamespace(
        name="قائمة الطعام",
        name_en=None,
        description=None,
        sort_order=0,
        is_active=True,
        manually_edited_at=None,
    )

    _writer()._update(
        "menu", menu, {"name": "قائمة الطعام", "is_active": False, "sort_order": 1}
    )

    assert menu.is_active is True
    assert menu.sort_order == 1


def test_a_publication_decision_is_not_a_pending_plan_change() -> None:
    # Otherwise every refresh would report an update the writer refuses to make,
    # the import would never converge, and `already_applied` would never fire.
    assert not _changed(
        "brand",
        {"name": "x", "name_en": None, "review_status": "approved", "is_active": True},
        {
            "name": "x",
            "name_en": None,
            "review_status": "pending_review",
            "is_active": False,
        },
    )
    assert not _changed(
        "menu",
        {"name": "m", "sort_order": 0, "is_active": True},
        {"name": "m", "sort_order": 0, "is_active": False},
    )
    assert _changed("brand", {"name": "x"}, {"name": "y"})


def test_an_omitted_location_is_not_a_pending_plan_change() -> None:
    stored = {"address": "Street 1", "city": "عمّان", "district": "تلاع العلي"}

    assert not _changed(
        "branch", stored, {"address": None, "city": None, "district": None}
    )
    assert _changed("branch", stored, {**stored, "address": "Street 2"})


def test_a_differently_keyed_brand_with_the_same_name_is_refused() -> None:
    class _CollisionSession:
        def scalar(self, _statement):
            return uuid.uuid4()

    with pytest.raises(CatalogImportError, match="duplicate"):
        _writer(_CollisionSession())._create(
            "brand", "brand:updated-key", {"name": "برجر ميكرز"}
        )


def test_losing_an_imported_row_fails_the_import() -> None:
    class _CountSession:
        def __init__(self, values: list[int]) -> None:
            self.values = list(values)

        def scalar(self, _statement):
            return self.values.pop(0) if self.values else 0

    # brand, branch, menu, category, item, price
    before = {
        "brand": 22,
        "branch": 22,
        "menu": 22,
        "category": 160,
        "item": 1022,
        "price": 1022,
    }
    session = _CountSession([22, 22, 22, 160, 1022, 1000])

    with pytest.raises(CatalogImportError, match="remove previously imported rows"):
        _assert_no_imported_rows_lost(session, STORE_ID, before)


def test_an_import_that_keeps_every_row_passes_the_guard() -> None:
    class _CountSession:
        def __init__(self, values: list[int]) -> None:
            self.values = list(values)

        def scalar(self, _statement):
            return self.values.pop(0) if self.values else 0

    before = {
        "brand": 22,
        "branch": 22,
        "menu": 22,
        "category": 160,
        "item": 1022,
        "price": 1022,
    }
    session = _CountSession([22, 22, 22, 160, 1022, 1022])

    _assert_no_imported_rows_lost(session, STORE_ID, before)
