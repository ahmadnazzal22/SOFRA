"""Historical audit copy: redaction, keyed pseudonyms, load and audit.

The seeded rows are synthetic and live in a dedicated disposable database. They
deliberately contain PII-shaped and secret-shaped strings so the package can
prove those strings never reach the de-identified copy.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.orm import Session

from app.services.finance.audit_copy import (
    PASSWORD_SENTINEL,
    REDACTED,
    AuditCopyError,
    Pseudonymizer,
    build_package,
    guard_source,
    guard_target,
    load_package,
    read_package,
    run_on_copy,
    verify_package,
    verify_schema_parity,
)
from app.services.finance.refund_audit import (
    LEDGER_INCONSISTENCY,
    MISSING_PROVIDER_EVIDENCE,
    REFERENCE_MISMATCH,
    VERIFIED,
    audit_succeeded_refunds,
)
from tests.ephemeral_postgres import BIN as _EPHEMERAL_BIN
from tests.ephemeral_postgres import EphemeralDatabase

KEY = b"test-only-pseudonym-key-32-bytes!"
SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "historical_audit_copy.py"
GATE = (
    Path(__file__).resolve().parents[2]
    / "scripts"
    / "verify_audit_source_orders.py"
)
PG_BIN = _EPHEMERAL_BIN


def _pg_tool(name: str) -> str:
    exe = PG_BIN / f"{name}.exe"
    return str(exe if exe.exists() else PG_BIN / name)
PII = {
    "phone": "+962791234567",
    "address": "12 Ammar bin Yasir St, Amman",
    "password": "$2b$12$SUPERSECRETSOURCEHASH",
    "sale_a": "TST2219000001",
    "sale_b": "TST2219000002",
    "sale_c": "TST2219000003",
    "sale_d": "TST2219000004",
    "extra_1": "TST2219009999",
    "extra_2": "TST2219008888",
    "reason": "Customer Ahmad asked for a refund",
    "actor": "admin@sofra.jo",
    "approver": "ops.manager@sofra.jo",
    "store": "Abu Ahmad Restaurant",
}
TS = datetime(2026, 3, 1, 10, 0, tzinfo=timezone.utc)


@dataclass
class AuditSource:
    url: str
    ids: dict = field(default_factory=dict)


def _run(args: list[str]) -> None:
    completed = subprocess.run(args, capture_output=True, text=True)
    if completed.returncode:
        detail = (completed.stderr or completed.stdout).strip()[:400]
        raise RuntimeError(f"{Path(args[0]).name} failed: {detail}")


def _audit_schema() -> str:
    schema = os.getenv("SOFRA_DB_SCHEMA", "sofra_core").strip() or "sofra_core"
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", schema):
        raise RuntimeError(f"Invalid SOFRA_DB_SCHEMA: {schema!r}")
    return schema


def _create_database(db: EphemeralDatabase, name: str) -> str:
    """Create an empty database with the *migrated* schema of ``sofra_test``.

    Alembic's supplied-connection guard only accepts ``sofra_test`` and the
    environment path refuses to run while ``SOFRA_TESTING=1``. Rather than
    weaken either guard, clone the schema that the migration chain produced with
    ``pg_dump --schema-only`` and restore it as the privileged role.
    """
    schema = _audit_schema()
    admin = create_engine(db.admin_url, isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
            conn.execute(text(f'CREATE DATABASE "{name}" OWNER sofra'))
            revision = conn.scalar(
                text(f'SELECT version_num FROM "{schema}".alembic_version')
            )
    finally:
        admin.dispose()

    source = str(make_url(db.admin_url).set(drivername="postgresql"))
    target = str(
        make_url(db.admin_url).set(drivername="postgresql", database=name)
    )
    workdir = Path(tempfile.mkdtemp(prefix="sofra-audit-schema-"))
    try:
        dump = workdir / "schema.sql"
        _run(
            [
                _pg_tool("pg_dump"),
                "--schema-only",
                "--no-owner",
                "--no-privileges",
                "--no-comments",
                "-f",
                str(dump),
                source,
            ]
        )
        _run(
            [
                _pg_tool("psql"),
                "-v",
                "ON_ERROR_STOP=1",
                "-q",
                "-f",
                str(dump),
                target,
            ]
        )
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    target_engine = create_engine(
        str(make_url(db.admin_url).set(database=name))
    )
    try:
        with target_engine.begin() as conn:
            conn.execute(text(f'GRANT USAGE ON SCHEMA "{schema}" TO sofra'))
            conn.execute(
                text(f'GRANT ALL ON ALL TABLES IN SCHEMA "{schema}" TO sofra')
            )
            conn.execute(
                text(f'GRANT ALL ON ALL SEQUENCES IN SCHEMA "{schema}" TO sofra')
            )
            conn.execute(
                text(
                    f'INSERT INTO "{schema}".alembic_version (version_num) VALUES (:v)'
                ),
                {"v": revision},
            )
            exists = conn.scalar(
                text("SELECT to_regclass(:name)"),
                {"name": f"{schema}.finance_refunds"},
            )
            assert exists is not None, "the cloned schema is missing finance_refunds"
    finally:
        target_engine.dispose()
    return str(make_url(db.test_url).set(database=name))


def _seed(engine) -> dict:
    brand, store, branch = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    customer = uuid.uuid4()
    ids = {
        "brand": brand,
        "store": store,
        "branch": branch,
        "customer": customer,
        "refunds": [],
    }
    with engine.begin() as conn:
        schema = _audit_schema()
        conn.execute(text(f'SET LOCAL search_path TO "{schema}", public'))
        conn.execute(
            text(
                "INSERT INTO brands (id, name, review_status, is_active, "
                "is_test_data) VALUES (:id, :name, 'approved', true, true)"
            ),
            {"id": brand, "name": PII["store"]},
        )
        conn.execute(
            text("INSERT INTO stores (id, name, is_active) VALUES (:id, :name, true)"),
            {"id": store, "name": PII["store"]},
        )
        conn.execute(
            text(
                "INSERT INTO branches (id, brand_id, store_id, name, "
                "timezone_name, is_test_data, data_verification_status, "
                "test_service_status, review_status, delivery_enabled) VALUES "
                "(:id, :brand, :store, :name, 'Asia/Amman', true, 'verified', "
                "'open', 'approved', true)"
            ),
            {"id": branch, "brand": brand, "store": store, "name": "Main"},
        )
        conn.execute(
            text(
                "INSERT INTO users (id, phone_e164, password_hash, status) "
                "VALUES (:id, :phone, :password, 'active')"
            ),
            {"id": customer, "phone": PII["phone"], "password": PII["password"]},
        )

        for index, spec in enumerate(
            (
                {"amount": 10, "sale": "a", "kind": "verified"},
                {"amount": 20, "sale": "b", "kind": "reference_mismatch"},
                {"amount": 5, "sale": "c", "kind": "missing_provider_evidence"},
                {"amount": 7, "sale": "d", "kind": "ledger_inconsistency"},
            )
        ):
            order, intent, refund, journal = (uuid.uuid4() for _ in range(4))
            moment = TS + timedelta(minutes=index)
            sale_reference = PII[f"sale_{spec['sale']}"]
            conn.execute(
                text(
                    "INSERT INTO orders (id, customer_id, branch_id, store_id, "
                    "status, payment_status, currency, subtotal, delivery_fee, "
                    "total, promotion_discount, delivery_discount, "
                    "loyalty_discount, discount_total, loyalty_points_redeemed, "
                    "delivery_address, latitude, longitude, delivery_location, "
                    "delivery_fee_source, is_test_order, idempotency_key, "
                    "request_hash, created_at, updated_at) VALUES (:id, "
                    ":customer, :branch, :store, 'delivered', 'refunded', 'JOD', "
                    ":total, 0, :total, 0, 0, 0, 0, 0, :address, 31.95, 35.93, "
                    "ST_SetSRID(ST_MakePoint(35.93, 31.95), 4326), 'test', true, "
                    ":idem, :hash, :ts, :ts)"
                ),
                {
                    "id": order,
                    "customer": customer,
                    "branch": branch,
                    "store": store,
                    "total": spec["amount"],
                    "address": PII["address"],
                    "idem": f"order-{index}",
                    "hash": hashlib.sha256(str(order).encode()).hexdigest(),
                    "ts": moment,
                },
            )
            conn.execute(
                text(
                    "INSERT INTO finance_payment_intents (id, order_id, "
                    "customer_id, store_id, amount, currency, method, status, "
                    "provider_code, provider_reference, idempotency_key, "
                    "metadata_json, expires_at, created_at, updated_at) VALUES "
                    "(:id, :order, :customer, :store, :amount, 'JOD', 'online', "
                    "'refunded', 'paytabs', :sale, :idem, '{}'::jsonb, "
                    ":expires, :ts, :ts)"
                ),
                {
                    "id": intent,
                    "order": order,
                    "customer": customer,
                    "store": store,
                    "amount": spec["amount"],
                    "sale": sale_reference,
                    "idem": f"pay-{index}",
                    "expires": moment + timedelta(minutes=15),
                    "ts": moment,
                },
            )
            journal_id = None
            if spec["kind"] != "missing_provider_evidence":
                journal_id = journal
                debit = spec["amount"]
                credit = 3 if spec["kind"] == "ledger_inconsistency" else debit
                conn.execute(
                    text(
                        "INSERT INTO finance_journal_entries (id, sequence, "
                        "reference, currency, idempotency_key, fingerprint, "
                        "occurred_at, recorded_at, actor, source_type, source_id, "
                        "reason, metadata_json) VALUES (:id, :seq, :reference, "
                        "'JOD', :idem, :fingerprint, :ts, :ts, :actor, 'refund', "
                        ":source, 'refund settlement', '{}'::jsonb)"
                    ),
                    {
                        "id": journal,
                        "seq": index + 1,
                        "reference": f"JR-{index} {PII['reason']}",
                        "idem": f"refund.settle:{refund}",
                        "fingerprint": hashlib.sha256(
                            str(journal).encode()
                        ).hexdigest(),
                        "ts": moment,
                        "actor": PII["actor"],
                        "source": str(refund),
                    },
                )
                for line_number, (side, amount) in enumerate(
                    (("debit", debit), ("credit", credit)), start=1
                ):
                    conn.execute(
                        text(
                            "INSERT INTO finance_journal_lines (id, "
                            "transaction_id, line_number, account_code, side, "
                            "amount, memo) VALUES (:id, :journal, :line, :code, "
                            ":side, :amount, :memo)"
                        ),
                        {
                            "id": uuid.uuid4(),
                            "journal": journal,
                            "line": line_number,
                            "code": (
                                "liability.customer_advance"
                                if side == "debit"
                                else "psp.clearance"
                            ),
                            "side": side,
                            "amount": amount,
                            "memo": PII["reason"],
                        },
                    )
            reference = {
                "verified": PII["extra_1"],
                "reference_mismatch": sale_reference,
                "ledger_inconsistency": PII["extra_2"],
            }.get(spec["kind"])
            conn.execute(
                text(
                    "INSERT INTO finance_refunds (id, payment_intent_id, "
                    "order_id, amount, currency, status, reason, "
                    "commission_policy, requested_by, approved_by, approved_at, "
                    "provider_reference, idempotency_key, journal_entry_id, "
                    "created_at, updated_at) VALUES (:id, :intent, :order, "
                    ":amount, 'JOD', 'succeeded', :reason, 'keep', :requested, "
                    ":approved, :ts, :reference, :idem, :journal, :ts, :ts)"
                ),
                {
                    "id": refund,
                    "intent": intent,
                    "order": order,
                    "amount": spec["amount"],
                    "reason": PII["reason"],
                    "requested": PII["actor"],
                    "approved": PII["approver"],
                    "ts": moment,
                    "reference": reference,
                    "idem": f"refund-{index}",
                    "journal": journal_id,
                },
            )
            ids["refunds"].append(
                {"id": refund, "intent": intent, "kind": spec["kind"]}
            )
    return ids


@pytest.fixture(scope="module")
def audit_source(
    isolated_test_database: EphemeralDatabase,
) -> AuditSource:
    url = _create_database(isolated_test_database, "sofra_audit_source")
    schema = _audit_schema()
    engine = create_engine(
        url, connect_args={"options": f"-c search_path={schema},public"}
    )
    try:
        ids = _seed(engine)
    finally:
        engine.dispose()
    return AuditSource(url=url, ids=ids)


def _package(tmp_path: Path, source: AuditSource, name: str = "package") -> Path:
    target = tmp_path / name
    build_package(
        source_url=source.url,
        confirm_source="sofra_audit_source",
        source_kind="snapshot",
        authorization_reference="CHG-TEST-0001",
        output_dir=target,
        key=KEY,
    )
    return target


def test_build_refuses_shared_and_production_databases() -> None:
    with pytest.raises(AuditCopyError):
        guard_source(
            "postgresql+psycopg://u@127.0.0.1:5432/sofra_dev",
            "sofra_dev",
            "snapshot",
            "CHG-1",
        )
    with pytest.raises(AuditCopyError):
        guard_source(
            "postgresql+psycopg://u@127.0.0.1:5432/sofra_prod_2025",
            "sofra_prod_2025",
            "snapshot",
            "CHG-1",
        )
    with pytest.raises(AuditCopyError):
        guard_source(
            "postgresql+psycopg://u@127.0.0.1:5432/sofra_test",
            "sofra_test",
            "production",
            "CHG-1",
        )
    with pytest.raises(AuditCopyError):
        guard_target("postgresql+psycopg://u@127.0.0.1:5432/sofra_dev", "sofra_dev")
    with pytest.raises(AuditCopyError):
        guard_target(
            "postgresql+psycopg://u@127.0.0.1:5432/sofra_test", "sofra_other"
        )


def test_cli_refuses_a_dev_source_without_connecting() -> None:
    completed = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "build",
            "--source-url",
            "postgresql+psycopg://u@127.0.0.1:1/sofra_dev",
            "--confirm-source-database",
            "sofra_dev",
            "--source-kind",
            "snapshot",
            "--authorization-reference",
            "CHG-1",
            "--output",
            "unused-package-dir",
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert completed.returncode == 2
    assert "sofra_dev" in completed.stderr
    assert "Refusing to run" in completed.stderr


def test_package_contains_no_pii_or_secrets(
    audit_source: AuditSource, tmp_path: Path
) -> None:
    package = _package(tmp_path, audit_source)
    manifest, rows = read_package(package)

    bodies = "".join(
        (package / entry["file"]).read_text(encoding="utf-8")
        for entry in manifest["tables"]
    )
    for marker in PII.values():
        assert marker not in bodies
    assert "@" not in bodies
    assert "sk_live" not in bodies

    users = rows["users"]
    assert users and all(row["phone_e164"].startswith("+9627") for row in users)
    assert all(row["password_hash"] == PASSWORD_SENTINEL for row in users)
    assert rows["orders"] and all(
        row["delivery_address"] == REDACTED for row in rows["orders"]
    )
    assert rows["finance_refunds"] and all(
        row["reason"] == REDACTED for row in rows["finance_refunds"]
    )
    assert all(
        row["provider_reference"] is None
        or row["provider_reference"].startswith("ref_")
        for row in rows["finance_refunds"]
    )
    assert verify_package(package)["issues"] == {}


def test_pseudonyms_preserve_relations_and_are_deterministic(
    audit_source: AuditSource, tmp_path: Path
) -> None:
    first = _package(tmp_path, audit_source, "first")
    second = _package(tmp_path, audit_source, "second")
    manifest, rows = read_package(first)

    p = Pseudonymizer(KEY)
    refunds = {row["id"]: row for row in rows["finance_refunds"]}
    for refund in audit_source.ids["refunds"]:
        mapped = p.uuid_for(refund["id"])
        assert mapped in refunds
        journals = [
            entry
            for entry in rows["finance_journal_entries"]
            if entry["source_id"] == mapped
        ]
        if refund["kind"] == "missing_provider_evidence":
            assert journals == []
            continue
        assert len(journals) == 1
        assert refunds[mapped]["journal_entry_id"] == journals[0]["id"]
        assert journals[0]["idempotency_key"] == f"refund.settle:{mapped}"

    mismatched = [
        row
        for row in rows["finance_refunds"]
        if row["provider_reference"] is not None
        and row["provider_reference"]
        == next(
            intent["provider_reference"]
            for intent in rows["finance_payment_intents"]
            if intent["id"] == row["payment_intent_id"]
        )
    ]
    assert len(mismatched) == 1

    for entry in manifest["tables"]:
        assert (first / entry["file"]).read_bytes() == (
            second / entry["file"]
        ).read_bytes()


def test_tampered_package_is_refused(
    audit_source: AuditSource, tmp_path: Path
) -> None:
    package = _package(tmp_path, audit_source)
    broken = tmp_path / "broken"
    shutil.copytree(package, broken)
    path = broken / "finance_refunds.jsonl"
    path.write_text(
        path.read_text(encoding="utf-8").replace("[redacted]", "leaked"),
        encoding="utf-8",
    )
    with pytest.raises(AuditCopyError):
        read_package(broken)
    with pytest.raises(AuditCopyError):
        verify_package(broken)


def test_imported_copy_audits_identically(
    isolated_test_database: EphemeralDatabase,
    audit_source: AuditSource,
    tmp_path: Path,
) -> None:
    package = _package(tmp_path, audit_source)
    schema = _audit_schema()
    source_engine = create_engine(
        audit_source.url, connect_args={"options": f"-c search_path={schema},public"}
    )
    try:
        with Session(source_engine) as session:
            session.execute(text(f'SET search_path TO "{schema}", public'))
            expected = audit_succeeded_refunds(session)
    finally:
        source_engine.dispose()

    name = "sofra_audit_copy"
    target_url = _create_database(isolated_test_database, name)
    report = run_on_copy(
        package_dir=package, target_url=target_url, confirm_target=name
    )

    assert report["package_issues"] == {}
    parity = report["schema_parity"]
    assert parity["clean"] is True, parity["issues"]
    assert parity["target_head"] == parity["expected_head"]
    # The import introduces nothing; the two data-quality defects of the seeded
    # source are preserved so the audit can classify them.
    assert report["integrity"]["introduced"] == {}
    assert report["integrity"]["issues"] == {
        "journal_unbalanced": 1,
        "refund_journal_missing": 1,
    }
    assert report["integrity"]["counts"]["finance_refunds"] == 4
    assert report["audit"]["total"] == expected.total == 4
    assert report["audit"]["counts"] == dict(expected.counts)
    assert report["audit"]["counts"] == {
        VERIFIED: 1,
        MISSING_PROVIDER_EVIDENCE: 1,
        REFERENCE_MISMATCH: 1,
        LEDGER_INCONSISTENCY: 1,
        "amount_currency_mismatch": 0,
        "requires_manual_review": 0,
    }
    assert report["audit"]["complete"] is True
    assert report["audit"]["conclusive"] is False
    coverage = report["integrity"]["coverage"]
    assert coverage["refunds"] == 4
    assert coverage["currencies"] == {"JOD": 4}
    assert coverage["with_provider_reference"] == 3
    assert coverage["with_journal"] == 3
    assert list(coverage["years"].values()) == [4]

    with pytest.raises(AuditCopyError, match="not empty"):
        run_on_copy(
            package_dir=package, target_url=target_url, confirm_target=name
        )


def test_schema_parity_rejects_a_different_head(
    isolated_test_database: EphemeralDatabase,
    audit_source: AuditSource,
    tmp_path: Path,
) -> None:
    package = _package(tmp_path, audit_source)
    name = "sofra_audit_headcheck"
    target_url = _create_database(isolated_test_database, name)
    schema = _audit_schema()
    engine = create_engine(
        target_url, connect_args={"options": f"-c search_path={schema},public"}
    )
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    f'UPDATE "{schema}".alembic_version '
                    "SET version_num = 'not-the-head'"
                )
            )
    finally:
        engine.dispose()

    parity = verify_schema_parity(package_dir=package, target_url=target_url)
    assert parity["clean"] is False
    assert parity["issues"] == {"target_head_mismatch": 1}
    with pytest.raises(AuditCopyError, match="not the same migrated head"):
        load_package(
            package_dir=package, target_url=target_url, confirm_target=name
        )


def test_orders_gate_accepts_a_test_only_source(
    audit_source: AuditSource, tmp_path: Path
) -> None:
    output = tmp_path / "gate.json"
    completed = subprocess.run(
        [
            sys.executable,
            str(GATE),
            "--source-url",
            audit_source.url,
            "--confirm-source-database",
            "sofra_audit_source",
            "--output",
            str(output),
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["orders"] == 4
    assert payload["non_test_orders"] == 0
    assert payload["null_flag_orders"] == 0
    assert "PASS" in completed.stdout


def test_orders_gate_refuses_a_dev_source() -> None:
    completed = subprocess.run(
        [
            sys.executable,
            str(GATE),
            "--source-url",
            "postgresql+psycopg://u@127.0.0.1:1/sofra_dev",
            "--confirm-source-database",
            "sofra_dev",
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert completed.returncode == 2
    assert "Refusing to run" in completed.stderr
