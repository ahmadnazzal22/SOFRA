from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.schemas.catalog import (
    BranchCreateRequest,
    BranchItemUpdateRequest,
    CatalogSearchResponse,
    OpeningHourCreateRequest,
)


def test_branch_requires_valid_timezone_and_paired_coordinates() -> None:
    branch = BranchCreateRequest(
        name="فرع تجريبي",
        timezone_name="Asia/Amman",
        latitude=32.07,
        longitude=36.09,
    )
    assert branch.latitude == 32.07
    assert branch.longitude == 36.09

    with pytest.raises(ValidationError, match="valid IANA timezone"):
        BranchCreateRequest(name="فرع", timezone_name="Mars/Olympus")

    with pytest.raises(ValidationError, match="provided together"):
        BranchCreateRequest(name="فرع", timezone_name="Asia/Amman", latitude=32.07)


def test_branch_item_requires_positive_price_and_currency_code() -> None:
    item = BranchItemUpdateRequest(price=Decimal("3.560"), is_available=True)
    assert item.currency == "JOD"

    with pytest.raises(ValidationError):
        BranchItemUpdateRequest(price=Decimal("0"), is_available=False)
    with pytest.raises(ValidationError):
        BranchItemUpdateRequest(
            price=Decimal("1.000"), currency="JD", is_available=True
        )


def test_opening_hours_support_overnight_intervals() -> None:
    proposed = OpeningHourCreateRequest(
        day_of_week=0, opens_at="09:00", closes_at="17:00"
    )
    assert proposed.verification_status == "proposed"
    OpeningHourCreateRequest(day_of_week=0, opens_at="20:00", closes_at="02:00")
    with pytest.raises(ValidationError, match="times must differ"):
        OpeningHourCreateRequest(day_of_week=0, opens_at="09:00", closes_at="09:00")
    with pytest.raises(ValidationError):
        OpeningHourCreateRequest(day_of_week=7, opens_at="09:00", closes_at="17:00")


def test_catalog_search_response_contains_only_explicit_catalog_data() -> None:
    branch_id = uuid.uuid4()
    result = {
        "brand_id": uuid.uuid4(),
        "brand_name": "علامة",
        "branch_id": branch_id,
        "branch_name": "فرع",
        "address": None,
        "branch_city": None,
        "branch_district": None,
        "timezone_name": "Asia/Amman",
        "is_test_data": False,
        "branch_service_status": "unknown",
        "delivery_radius_m": None,
        "delivery_fee": None,
        "delivery_fee_currency": None,
        "delivery_available": None,
        "menu_id": uuid.uuid4(),
        "menu_name": "القائمة",
        "category_id": uuid.uuid4(),
        "category_name": "وجبات",
        "item_id": uuid.uuid4(),
        "item_name": "وجبة",
        "description": None,
        "image_url": None,
        "price": Decimal("4.250"),
        "currency": "JOD",
        "is_available": False,
        "is_orderable": False,
        "distance_m": None,
    }

    response = CatalogSearchResponse(query="وجبة", results=[result])

    assert response.results[0].branch_id == branch_id
    assert response.results[0].price == Decimal("4.250")
    assert response.results[0].is_available is False
    assert response.results[0].is_orderable is False
