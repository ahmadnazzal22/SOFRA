"""Targeted regressions for report/export integrity defects found in the
Final Financial Command Center Acceptance Audit.
"""

from __future__ import annotations

import csv
import io
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models.finance import FinanceJournalEntry
from app.services.finance.ledger.entries import credit, debit
from app.services.finance.reports import FinanceReports


def test_csv_export_neutralises_formula_injection() -> None:
    rows = [
        {
            "name": "=SUM(1+1)",
            "reason": "@SUM(A1:A9)",
            "note": "+cmd|'/c calc'!A0",
            "negative": "-2+3",
            "money": "-3.500",
            "count": "5.000",
        }
    ]
    columns = ["name", "reason", "note", "negative", "money", "count"]
    payload = FinanceReports.csv_export(rows, columns)
    assert payload.startswith(b"\xef\xbb\xbf")
    reader = csv.reader(io.StringIO(payload.decode("utf-8-sig")))
    assert next(reader) == columns
    values = next(reader)
    assert dict(zip(columns, values)) == {
        "name": "'=SUM(1+1)",
        "reason": "'@SUM(A1:A9)",
        "note": "'+cmd|'/c calc'!A0",
        "negative": "'-2+3",
        "money": "-3.500",
        "count": "5.000",
    }


def test_recent_entries_respects_selected_period(finance_db) -> None:
    now = datetime.now(timezone.utc)
    postings = [debit("cash.korsera", "1.000"), credit("revenue.other", "1.000")]
    finance_db.service.post_journal(
        reference="old",
        postings=postings,
        idempotency_key="recent-old",
        source_type="manual",
        occurred_at=now - timedelta(days=30),
    )
    finance_db.service.post_journal(
        reference="new",
        postings=postings,
        idempotency_key="recent-new",
        source_type="manual",
        occurred_at=now - timedelta(hours=1),
    )
    finance_db.commit()
    result = finance_db.reports.overview(now - timedelta(days=1), now)
    assert [entry["reference"] for entry in result["recent_entries"]] == ["new"]


def test_reversal_preserves_source_provenance(finance_db) -> None:
    original = finance_db.service.post_journal(
        reference="commission-sale",
        postings=[
            debit("cash.korsera", "4.000"),
            credit("revenue.commission", "4.000"),
        ],
        idempotency_key="reversal-provenance",
        source_type="commission",
        source_id="order-123",
    )
    reversal = finance_db.service.reverse_journal(
        original.id, idempotency_key="reversal-provenance-rev", reason="audit"
    )
    finance_db.commit()
    assert reversal.source_type == "reversal"
    assert reversal.source_id == str(original.id)
    assert "original_reference" in reversal.metadata_json
    assert reversal.metadata_json["original_reference"] == original.reference
    assert len(list(finance_db.session.scalars(select(FinanceJournalEntry)))) == 2
