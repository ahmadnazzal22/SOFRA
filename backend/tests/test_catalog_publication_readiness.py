"""Publication readiness diagnoses every gate the public catalog applies.

These tests are database-free: the evaluator takes plain facts, so a catalog
state can be stated exactly and the resulting blockers asserted. A branch is
reported visible only when it passes every gate, which is what makes an empty
customer search explainable instead of mysterious.
"""

from __future__ import annotations

import uuid
from dataclasses import replace

from app.services.catalog_publication.readiness import (
    BranchPublicationFacts,
    CatalogReadiness,
    evaluate_branch,
)


def _facts(**overrides) -> BranchPublicationFacts:
    base = BranchPublicationFacts(
        branch_id=str(uuid.uuid4()),
        branch_name="الفرع الرئيسي",
        brand_id=str(uuid.uuid4()),
        brand_name="مطعم حقيقي",
        store_id=str(uuid.uuid4()),
        store_name="متجر الاختبار",
        branch_review_status="approved",
        brand_review_status="approved",
        brand_is_active=True,
        store_is_active=True,
        has_location=True,
        city="عمّان",
        district="تلاع العلي",
        confirmed_opening_hours=7,
        total_menus=1,
        active_menus=1,
        active_menu_items=40,
        priced_items=40,
        available_items=40,
        is_test_data=False,
        source_key="branch:abc:main",
    )
    return replace(base, **overrides)


def test_a_fully_published_branch_is_visible_without_blockers() -> None:
    readiness = evaluate_branch(_facts())

    assert readiness.publicly_visible is True
    assert readiness.blockers == ()
    assert readiness.warnings == ()


def test_an_imported_draft_branch_reports_every_missing_requirement() -> None:
    readiness = evaluate_branch(
        _facts(
            branch_review_status="draft",
            brand_review_status="pending_review",
            brand_is_active=False,
            has_location=False,
            city=None,
            district=None,
            confirmed_opening_hours=0,
            total_menus=1,
            active_menus=0,
            active_menu_items=0,
            priced_items=40,
            available_items=0,
        )
    )

    assert readiness.publicly_visible is False
    # Fixed order: approval, activation, location and hours, then menu/items.
    assert readiness.blockers == (
        "brand_not_approved",
        "brand_inactive",
        "branch_not_approved",
        "location_missing",
        "opening_hours_missing",
        "no_active_menu",
        "no_available_items",
    )
    assert "city_missing" in readiness.warnings
    assert "district_missing" in readiness.warnings
    assert any(
        detail.startswith("location_missing:") for detail in readiness.blocker_details
    )


def test_test_data_is_never_part_of_the_real_catalog() -> None:
    readiness = evaluate_branch(_facts(is_test_data=True))

    assert readiness.publicly_visible is False
    assert readiness.blockers == ("test_data",)


def test_inactive_store_blocks_publication() -> None:
    readiness = evaluate_branch(_facts(store_is_active=False))

    assert readiness.blockers == ("store_inactive",)


def test_an_approved_branch_without_confirmed_hours_stays_blocked() -> None:
    readiness = evaluate_branch(_facts(confirmed_opening_hours=0))

    assert readiness.blockers == ("opening_hours_missing",)


def test_available_items_in_an_inactive_menu_do_not_count() -> None:
    readiness = evaluate_branch(
        _facts(
            active_menus=0,
            available_items=0,
            total_menus=1,
            active_menu_items=0,
        )
    )

    assert readiness.blockers == ("no_active_menu", "no_available_items")
    # A single inactive menu is already reported by ``no_active_menu``; the
    # partial-chain warning is reserved for a branch with mixed menus.
    assert "menu_chain_inactive" not in readiness.warnings


def test_warnings_report_visibility_gaps_without_hiding_the_branch() -> None:
    readiness = evaluate_branch(
        _facts(
            district=None,
            total_menus=2,
            active_menus=1,
            active_menu_items=40,
            priced_items=30,
            available_items=10,
        )
    )

    assert readiness.publicly_visible is True
    assert readiness.warnings == (
        "district_missing",
        "items_missing_price",
        "items_unavailable",
        "menu_chain_inactive",
    )


def test_report_serializes_the_evidence_a_reviewer_needs() -> None:
    readiness = evaluate_branch(_facts(has_location=False))
    payload = readiness.to_dict()

    assert payload["publicly_visible"] is False
    assert payload["blockers"] == ["location_missing"]
    assert payload["menus"] == {"total": 1, "active": 1}
    assert payload["items"] == {
        "active_menu_items": 40,
        "priced": 40,
        "available": 40,
    }
    assert payload["source_key"] == "branch:abc:main"


def test_catalog_summary_counts_blockers_by_code() -> None:
    from datetime import datetime, timezone

    visible = evaluate_branch(_facts())
    blocked = evaluate_branch(_facts(branch_review_status="draft", has_location=False))
    readiness = CatalogReadiness(
        generated_at=datetime.now(timezone.utc),
        store_id=None,
        branches=(visible, blocked),
        brands={"total": 1, "approved": 1, "active": 1},
    )

    summary = readiness.to_dict()["summary"]

    assert summary["branches"] == 2
    assert summary["publicly_visible_branches"] == 1
    assert summary["blockers_by_code"]["branch_not_approved"] == 1
    assert summary["blockers_by_code"]["location_missing"] == 1
    assert summary["blockers_by_code"]["test_data"] == 0
