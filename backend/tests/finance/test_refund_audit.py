"""Legacy refund audit: each classification, plus read-only and CLI guardrails.

Fixtures are synthetic rows in the isolated finance database. Nothing here
touches a shared database, and the audit itself must never write.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.engine import make_url

from app.models.finance import (
    FinanceJournalEntry,
    FinanceJournalLine,
    FinancePaymentIntent,
    FinanceRefund,
)
from app.services.finance.refund_audit import (
    AMOUNT_CURRENCY_MISMATCH,
    LEDGER_INCONSISTENCY,
    MISSING_PROVIDER_EVIDENCE,
    REFERENCE_MISMATCH,
    REQUIRES_MANUAL_REVIEW,
    VERIFIED,
    audit_succeeded_refunds,
    summarize,
)
from tests.finance.conftest import FinanceFixture, ScriptedRefundProvider

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "audit_legacy_refunds.py"


def _load_audit_module():
    """Load the CLI by path so its guards can be tested without a subprocess."""
    spec = importlib.util.spec_from_file_location(
        "audit_legacy_refunds_under_test", SCRIPT
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(spec.name, None)
    return module


def _settled_refund(
    finance_db: FinanceFixture,
    *,
    key: str = "a",
    total: str = "20.000",
    amount: str = "20.000",
) -> tuple[FinancePaymentIntent, FinanceRefund]:
    """Create a genuinely provider-backed, journaled refund."""
    service = finance_db.service
    order_id = finance_db.order(total=total)
    intent = service.create_payment_intent(
        order_id=order_id, idempotency_key=f"pay.audit.{key}", provider_code="paytabs"
    )
    service.mark_payment_captured(intent.id, f"capture.audit.{key}")
    # Maker-checker: the request creator may never approve its own refund,
    # so the refund is requested by an actor other than the service admin.
    requested = service.request_refund(
        payment_intent_id=intent.id,
        amount=Decimal(amount),
        reason="audit fixture",
        commission_policy="keep",
        idempotency_key=f"refund.audit.{key}",
        requested_by="test.refund-requester",
    )
    service.approve_refund(requested.id)
    settled = service.submit_refund(requested.id)
    finance_db.commit()
    assert settled.status == "succeeded"
    return intent, settled


def test_provider_backed_refund_is_verified(
    finance_db: FinanceFixture, monkeypatch: pytest.MonkeyPatch, refund_provider
) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    intent, refund = _settled_refund(finance_db)
    report = audit_succeeded_refunds(finance_db.session)

    assert report.total == 1
    assert report.counts[VERIFIED] == 1
    assert report.ok is True
    finding = report.findings[0]
    assert finding.classification == VERIFIED
    assert finding.issues == ()
    assert finding.provider_code == "paytabs"
    # The refund schema never stored the provider cart id, so a historical row
    # still needs one read-only PayTabs query before it is relied upon.
    assert finding.provider_query_required is True
    assert finding.journal_count == 1
    assert list(summarize(report))[0] == "refunds audited: 1"


def test_missing_provider_reference_is_flagged(
    finance_db: FinanceFixture, monkeypatch: pytest.MonkeyPatch, refund_provider
) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    _intent, refund = _settled_refund(finance_db)
    refund.provider_reference = None
    finance_db.commit()

    report = audit_succeeded_refunds(finance_db.session)
    assert report.counts[MISSING_PROVIDER_EVIDENCE] == 1
    assert "no_provider_reference" in report.findings[0].issues
    assert report.ok is False


def test_refund_reusing_the_sale_reference_is_flagged(
    finance_db: FinanceFixture, monkeypatch: pytest.MonkeyPatch, refund_provider
) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    intent, refund = _settled_refund(finance_db)
    refund.provider_reference = intent.provider_reference
    finance_db.commit()

    report = audit_succeeded_refunds(finance_db.session)
    assert report.counts[REFERENCE_MISMATCH] == 1
    assert "refund_reference_equals_sale_reference" in report.findings[0].issues


def test_currency_mismatch_is_flagged(
    finance_db: FinanceFixture, monkeypatch: pytest.MonkeyPatch, refund_provider
) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    _intent, refund = _settled_refund(finance_db)
    refund.currency = "USD"
    finance_db.commit()

    report = audit_succeeded_refunds(finance_db.session)
    assert report.counts[AMOUNT_CURRENCY_MISMATCH] == 1
    assert "currency_mismatch" in report.findings[0].issues


def test_unbalanced_refund_journal_is_flagged(
    finance_db: FinanceFixture, monkeypatch: pytest.MonkeyPatch, refund_provider
) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    _intent, refund = _settled_refund(finance_db)
    line = finance_db.session.scalar(
        select(FinanceJournalLine).where(
            FinanceJournalLine.transaction_id == refund.journal_entry_id,
            FinanceJournalLine.side == "debit",
        )
    )
    assert line is not None
    line.amount = line.amount + Decimal("1.000")
    finance_db.commit()

    report = audit_succeeded_refunds(finance_db.session)
    assert report.counts[LEDGER_INCONSISTENCY] == 1
    assert "journal_unbalanced" in report.findings[0].issues


def test_duplicate_refund_journals_are_flagged(
    finance_db: FinanceFixture, monkeypatch: pytest.MonkeyPatch, refund_provider
) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    _intent, refund = _settled_refund(finance_db)
    original = finance_db.session.get(FinanceJournalEntry, refund.journal_entry_id)
    assert original is not None
    next_sequence = (
        finance_db.session.scalar(select(func.max(FinanceJournalEntry.sequence))) or 0
    ) + 1
    duplicate = FinanceJournalEntry(
        sequence=next_sequence,
        reference=f"refund:{refund.id}",
        currency=refund.currency,
        idempotency_key=f"refund.settle.duplicate:{refund.id}",
        fingerprint="0" * 64,
        occurred_at=original.occurred_at,
        recorded_at=original.recorded_at,
        actor="audit.fixture",
        source_type="refund",
        source_id=str(refund.id),
        reason="duplicate fixture",
        metadata_json={},
    )
    finance_db.session.add(duplicate)
    finance_db.session.flush()
    finance_db.session.add(
        FinanceJournalLine(
            transaction_id=duplicate.id,
            line_number=1,
            account_code="liability.customer_advance",
            side="debit",
            amount=refund.amount,
        )
    )
    finance_db.commit()

    report = audit_succeeded_refunds(finance_db.session)
    assert report.counts[LEDGER_INCONSISTENCY] == 1
    assert "duplicate_refund_journals" in report.findings[0].issues
    assert report.findings[0].journal_count == 2


def test_missing_approval_requires_manual_review(
    finance_db: FinanceFixture, monkeypatch: pytest.MonkeyPatch, refund_provider
) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    _intent, refund = _settled_refund(finance_db)
    refund.approved_by = None
    refund.approved_at = None
    finance_db.commit()

    report = audit_succeeded_refunds(finance_db.session)
    assert report.counts[REQUIRES_MANUAL_REVIEW] == 1
    assert report.findings[0].issues == ("missing_approval",)


def test_mixed_rows_are_counted_per_classification(
    finance_db: FinanceFixture, monkeypatch: pytest.MonkeyPatch, refund_provider
) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    _intent_a, refund_a = _settled_refund(finance_db, key="a")
    _intent_b, refund_b = _settled_refund(finance_db, key="b")
    _intent_c, refund_c = _settled_refund(finance_db, key="c")
    refund_b.provider_reference = None
    refund_c.currency = "USD"
    finance_db.commit()

    report = audit_succeeded_refunds(finance_db.session)
    assert report.total == 3
    assert report.counts[VERIFIED] == 1
    assert report.counts[MISSING_PROVIDER_EVIDENCE] == 1
    assert report.counts[AMOUNT_CURRENCY_MISMATCH] == 1
    assert report.ok is False

    limited = audit_succeeded_refunds(finance_db.session, limit=2)
    assert limited.total == 2


def test_audit_never_writes(
    finance_db: FinanceFixture, monkeypatch: pytest.MonkeyPatch, refund_provider
) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    _intent, refund = _settled_refund(finance_db)
    journals = finance_db.session.scalar(
        select(func.count()).select_from(FinanceJournalEntry)
    )
    lines = finance_db.session.scalar(
        select(func.count()).select_from(FinanceJournalLine)
    )
    status = refund.status

    audit_succeeded_refunds(finance_db.session)

    assert len(finance_db.session.new) == 0
    assert len(finance_db.session.dirty) == 0
    assert (
        finance_db.session.scalar(select(func.count()).select_from(FinanceJournalEntry))
        == journals
    )
    assert (
        finance_db.session.scalar(select(func.count()).select_from(FinanceJournalLine))
        == lines
    )
    finance_db.session.refresh(refund)
    assert refund.status == status


def test_audit_tolerates_an_empty_database(finance_db: FinanceFixture) -> None:
    report = audit_succeeded_refunds(finance_db.session)
    assert report.total == 0
    assert report.counts == {}
    assert report.ok is True


def test_audit_cli_refuses_a_shared_database() -> None:
    completed = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--database-url",
            "postgresql+psycopg://user@127.0.0.1:5432/sofra_dev",
            "--confirm-database",
            "sofra_dev",
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert completed.returncode == 2
    assert "Refusing to run" in (completed.stderr + completed.stdout)


def test_audit_cli_requires_a_matching_confirmation() -> None:
    completed = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--database-url",
            "postgresql+psycopg://user@127.0.0.1:5432/sofra_refund_audit",
            "--confirm-database",
            "somewhere_else",
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert completed.returncode == 2
    assert "confirm-database" in (completed.stderr + completed.stdout)


# ------------------------------------------------------- scoped / inconclusive
def test_scoped_audit_is_marked_incomplete(
    finance_db: FinanceFixture, monkeypatch: pytest.MonkeyPatch, refund_provider
) -> None:
    """A limited run cannot prove the rest of the table is healthy."""
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    _settled_refund(finance_db, key="scoped-a")
    _settled_refund(finance_db, key="scoped-b")

    full = audit_succeeded_refunds(finance_db.session)
    assert full.total == 2
    assert full.complete is True
    assert full.conclusive is True

    scoped = audit_succeeded_refunds(finance_db.session, limit=1)
    assert scoped.total == 1
    assert scoped.complete is False
    assert scoped.conclusive is False
    assert scoped.as_dict()["complete"] is False


def test_audit_cli_exits_three_when_nothing_was_examined(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An empty result is inconclusive: the CLI must not report success."""
    from sqlalchemy.engine import make_url

    from app.services.finance.refund_audit import RefundAuditReport

    module = _load_audit_module()
    url = f"sqlite:///{(tmp_path / 'audit_empty.db').as_posix()}"
    name = make_url(url).database
    assert name is not None

    monkeypatch.setattr(
        module,
        "audit_succeeded_refunds",
        lambda *args, **kwargs: RefundAuditReport(total=0, counts={}, findings=()),
    )
    code = module.main(["--database-url", url, "--confirm-database", name])
    assert code == 3


def test_audit_cli_rejects_an_invalid_limit(tmp_path) -> None:
    from sqlalchemy.engine import make_url

    module = _load_audit_module()
    url = f"sqlite:///{(tmp_path / 'audit_limit.db').as_posix()}"
    name = make_url(url).database
    assert name is not None
    with pytest.raises(SystemExit) as exit_info:
        module.main(
            ["--database-url", url, "--confirm-database", name, "--limit", "0"]
        )
    assert exit_info.value.code == 2


def test_audit_cli_rejects_an_invalid_timestamp(tmp_path) -> None:
    from sqlalchemy.engine import make_url

    module = _load_audit_module()
    url = f"sqlite:///{(tmp_path / 'audit_time.db').as_posix()}"
    name = make_url(url).database
    assert name is not None
    with pytest.raises(SystemExit) as exit_info:
        module.main(
            [
                "--database-url",
                url,
                "--confirm-database",
                name,
                "--created-before",
                "yesterday-ish",
            ]
        )
    assert exit_info.value.code == 2


def test_audit_cli_reports_a_schema_error_without_a_traceback(tmp_path) -> None:
    """Pointing the tool at the wrong database exits 2 with a clean message."""
    from sqlalchemy.engine import make_url

    module = _load_audit_module()
    url = f"sqlite:///{(tmp_path / 'audit_noschema.db').as_posix()}"
    name = make_url(url).database
    assert name is not None
    code = module.main(["--database-url", url, "--confirm-database", name])
    assert code == 2


# --------------------------------------- real snapshot handover, end to end
def _write_snapshot(path: Path, *, with_refund: bool) -> None:
    """Materialise a plain SQLite snapshot the way a handover would arrive.

    The CLI process opens this file itself, so nothing is injected: if the audit
    needed a PostGIS function to read the order, this would fail.
    """
    from sqlalchemy import create_engine, event
    from sqlalchemy.orm import sessionmaker

    from app.db.base import Base
    from tests.finance import conftest as finance_conftest

    engine = create_engine(
        f"sqlite:///{path.as_posix()}", connect_args={"check_same_thread": False}
    )

    @event.listens_for(engine, "connect")
    def _register_geoalchemy_shim(dbapi_connection, _record) -> None:
        # Writer-side only: the model mapping reads the Order geometry here.
        dbapi_connection.create_function("AsEWKB", 1, lambda value: value)

    with engine.begin() as connection:
        for statement in finance_conftest._PARENT_DDL.strip().split(";"):
            if statement.strip():
                connection.exec_driver_sql(statement)
    Base.metadata.create_all(engine, tables=finance_conftest._FINANCE_TABLES)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = factory()
    try:
        service = finance_conftest.FinanceService(session, actor="test.admin")
        service.seed_chart()
        session.commit()
        fixture = FinanceFixture(
            session=session,
            service=service,
            reports=finance_conftest.FinanceReports(session),
            engine=engine,
            factory=factory,
            parent_ddl=finance_conftest._PARENT_DDL,
            finance_tables=tuple(finance_conftest._FINANCE_TABLES),
        )
        if with_refund:
            _settled_refund(fixture, key="snapshot")
    finally:
        session.close()
        engine.dispose()


def test_audit_cli_reads_a_plain_sqlite_snapshot_end_to_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    monkeypatch.setattr(
        "app.services.finance.service.get_payment_provider",
        lambda: ScriptedRefundProvider(),
    )
    snapshot = tmp_path / "refund_snapshot.db"
    _write_snapshot(snapshot, with_refund=True)

    output = tmp_path / "audit_report.json"
    url = f"sqlite:///{snapshot.as_posix()}"
    name = make_url(url).database
    assert name is not None
    completed = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--database-url",
            url,
            "--confirm-database",
            name,
            "--output",
            str(output),
        ],
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["database"].endswith("refund_snapshot.db")
    assert payload["total"] == 1
    assert payload["counts"][VERIFIED] == 1
    assert payload["conclusive"] is True
    assert payload["findings"][0]["classification"] == VERIFIED
    assert payload["findings"][0]["provider_query_required"] is True


def test_audit_cli_runs_end_to_end_against_the_disposable_postgres_cluster(
    tmp_path: Path,
) -> None:
    """The CLI talks to real PostgreSQL, not only to a SQLite snapshot.

    No succeeded refund is fabricated inside the migrated cluster, so the run
    may legitimately be inconclusive (exit 3). What is proven here is the real
    PostgreSQL read path, the schema lookup and the JSON contract.
    """
    url = os.environ.get("TEST_DATABASE_URL")
    assert url and "sofra_test" in url
    output = tmp_path / "pg_audit.json"
    completed = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--database-url",
            url,
            "--confirm-database",
            "sofra_test",
            "--output",
            str(output),
        ],
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert completed.returncode in {0, 1, 3}, completed.stderr
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["database"].endswith("sofra_test")
    assert payload["total"] == sum(payload["counts"].values())
    if completed.returncode == 3:
        assert payload["conclusive"] is False
        assert "inconclusive" in completed.stderr


def test_audit_cli_reports_an_empty_snapshot_as_inconclusive(
    tmp_path: Path,
) -> None:
    """An empty handover must not be read as a clean audit."""
    snapshot = tmp_path / "empty_snapshot.db"
    _write_snapshot(snapshot, with_refund=False)
    url = f"sqlite:///{snapshot.as_posix()}"
    name = make_url(url).database
    assert name is not None
    completed = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--database-url",
            url,
            "--confirm-database",
            name,
        ],
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert completed.returncode == 3
    assert "inconclusive" in completed.stderr
