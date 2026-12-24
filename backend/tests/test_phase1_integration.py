"""Phase 1 integration foundation: contract, HMAC, outbox, inbox, isolation.

Every test runs on the disposable PostgreSQL cluster created by
``tests/ephemeral_postgres.py``. The integration tables live in their own
``integration`` schema and are created/dropped by this module only. No product
table, order amount, discount or loyalty ledger row is modified.

No live provider, socket, secret from the environment or external message is
used. The peer repository modules are loaded directly from disk for the
cross-repository wire-compatibility checks.
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import os
import sys
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.db.session import create_test_database_engine
from app.integration import contract, inbox, models, outbox, security, transport

BACKEND_ROOT = Path(__file__).resolve().parents[1]
OWNER = "freebuff"
PEER = "opencode"
EXPECTED_HEAD = "i20261126whook"
# Exact Alembic history handed over with Phase 1. Additive revisions outside
# Phase 1 are allowed only when explicitly reviewed and listed below.
BASELINE_REVISIONS = {
    "i20261126whook": ("h20261125int", "i20261126_webhook_retry.py"),
    "h20261125int": ("g20261124scope", "h20261125_integration_closure.py"),
    "g20261124scope": ("f20261123cour", "g20261124_brand_scope_and_hours.py"),
    "f20261123cour": ("e20261121fin", "f20261123_courier_tracking.py"),
    "e20261121fin": ("d20261120pyld", "e20261121_finance_core.py"),
    "d20261120pyld": (
        ("c20261113mfa", "d20261117assistantmemory"),
        "d20261120_promotions_loyalty_delivery.py",
    ),
    "c20261113mfa": ("c20261112audit", "c20261113_admin_mfa.py"),
    "c20261112audit": ("c20261112perm", "c20261112_audit_append_only.py"),
    "c20261112perm": ("c20261111invotp", "c20261112_permission_seed.py"),
    "d20261117assistantmemory": (
        "d20261116storebranch",
        "d20261117_assistant_memory_consent.py",
    ),
    "d20261116storebranch": (
        "d20261115ord",
        "d20261116_store_branch_one_to_many.py",
    ),
    "d20261115ord": ("d20261114zrq", "d20261115_order_lifecycle.py"),
    "d20261114zrq": ("d20261111src", "d20261114_zarqa_test_catalog.py"),
    "d20261111src": ("d20261111catalog", "d20261111_source_staging.py"),
    "d20261111catalog": ("c20261111invotp", "d20261111_catalog.py"),
    "c20261111invotp": ("c20261110auth", "c20261111_invitation_otp.py"),
    "c20261110auth": (None, "c20261110_auth_foundation.py"),
}
APPROVED_EXTERNAL_REVISIONS: dict[str, dict[str, str]] = {
    "j20261126inbox": {
        "down_revision": "i20261126whook",
        "filename": "j20261126_customer_notifications.py",
        "purpose_table": "customer_notifications",
        "purpose_constraint": "uq_customer_notifications_dedupe",
    },
    "k20261126courierops": {
        "down_revision": "j20261126inbox",
        "filename": "k20261126_courier_offers_cod.py",
        "purpose_table": "courier_offers",
        "purpose_constraint": "uq_courier_offers_live_order",
    },
    "l20261126financecustody": {
        "down_revision": "k20261126courierops",
        "filename": "l20261126_finance_custody_addendum.py",
        "purpose_table": "courier_cod_destinations",
        "purpose_constraint": "uq_courier_cod_destination_active",
    },
    # Operational control for the finance reconciliation scheduler: a
    # deployment-wide pause row and per-worker heartbeats. Additive, no money
    # columns, and reviewed with the Refund operational-readiness work.
    "m20261126schedulercontrol": {
        "down_revision": "l20261126financecustody",
        "filename": "m20261126_scheduler_control.py",
        "purpose_table": "finance_scheduler_control",
        "purpose_constraint": "ck_finance_scheduler_state",
    },
    # Owner-approved delivery funding metadata and the initial pending loyalty
    # review cases. The final decision vocabulary is added by the next revision.
    "n20261127fundingreview": {
        "down_revision": "m20261126schedulercontrol",
        "filename": "n20261127_funding_loyalty_review.py",
        "purpose_table": "loyalty_review_cases",
        "purpose_constraint": "uq_loyalty_review_cases_order",
    },
    # Final closure: explicit KEEP_POINTS / REVERSE_POINTS decisions, an empty
    # owner-designation gate, and the phone-reveal permission with no grants.
    "o20261127loyaltyreviewreveal": {
        "down_revision": "n20261127fundingreview",
        "filename": "o20261127_loyalty_review_phone_reveal.py",
        "purpose_table": "loyalty_review_decisions",
        "purpose_constraint": "uq_loyalty_review_decisions_case",
    },
    # SOFRA Driver closure: the independent delivery_failed outcome, server-side
    # idempotency for courier transitions, out-of-address records and the empty
    # GPS-exception authorization gate. Additive; no existing row is rewritten.
    "p20261201deliveryexc": {
        "down_revision": "o20261127loyaltyreviewreveal",
        "filename": "p20261201_delivery_exceptions.py",
        "purpose_table": "delivery_failures",
        "purpose_constraint": "uq_delivery_failures_order",
    },
    # Courier tracking delivery (revision present in the chain before Task
    # 73203; recorded here so the Phase 1 baseline guard stays exact).
    "k20261202courier": {
        "down_revision": "p20261201deliveryexc",
        "filename": "k20261202courier.py",
        "purpose_table": "courier_profiles",
        "purpose_constraint": "courier_profiles_pkey",
    },
    # Task 73203: link one verified Google subject to one existing, phone-
    # verified SOFRA user. Additive only: no users column is altered, no account
    # can exist without a phone number, and admin accounts are refused so MFA is
    # never bypassed.
    "q20261204oauthidentities": {
        "down_revision": "k20261202courier",
        "filename": "q20261204_oauth_identities.py",
        "purpose_table": "oauth_identities",
        "purpose_constraint": "uq_oauth_identities_provider_subject",
    },
    # Standalone Google customer sign-in: user columns become nullable/optional
    # and the email/verification columns are added with IF NOT EXISTS guards.
    "r20261204googlelogin": {
        "down_revision": "q20261204oauthidentities",
        "filename": "r20261204_google_login.py",
        "purpose_table": "users",
        "purpose_constraint": "",
    },
    # Admin-dashboard catalog import tracking: additive nullable columns plus
    # one unique constraint per catalog table (NULLs stay allowed).
    "s20261205_admin_catalog": {
        "down_revision": "r20261204googlelogin",
        "filename": "s20261205_admin_catalog.py",
        "purpose_table": "brands",
        "purpose_constraint": "source_key",
    },
    # Customer profile completion: users.full_name / users.profile_completed,
    # which the auth profile flow already reads and writes.
    "t20261205_user_profile": {
        "down_revision": "s20261205_admin_catalog",
        "filename": "t20261205_user_profile_fields.py",
        "purpose_table": "users",
        "purpose_constraint": "profile_completed",
    },
    # Google Sign-In nonce: server-issued, single-use nonces with TTL and
    # atomic concurrency protection for Google ID Token binding.
    "m20261206google_nonce": {
        "down_revision": "t20261205_user_profile",
        "filename": "m20261206_google_nonce.py",
        "purpose_table": "google_nonces",
        "purpose_constraint": "ck_google_nonces_min_length",
    },
    # Schema/model drift repair: the ORM User model declared email columns but
    # no migration created them, so freshly migrated databases failed.
    "n20261208useremail": {
        "down_revision": "m20261206google_nonce",
        "filename": "n20261208_user_email_columns.py",
        "purpose_table": "users",
        "purpose_constraint": "uq_users_email",
    },
    # OTP delivery receipt reconciliation (WAHA ack polling by message id).
    "o20261210otpreceipt": {
        "down_revision": "n20261208useremail",
        "filename": "o20261210_otp_delivery_receipts.py",
        "purpose_table": "otp_delivery_receipts",
        "purpose_constraint": "uq_otp_delivery_receipts_provider_message",
    },
    # Admin-created staff/courier accounts need a username login handle.
    "u20261211_user_username": {
        "down_revision": "o20261210otpreceipt",
        "filename": "u20261211_user_username.py",
        "purpose_table": "users",
        "purpose_constraint": "username",
    },
    # Global staff role (distinct from admin) for the staff portal.
    "v20261211_staff_role": {
        "down_revision": "u20261211_user_username",
        "filename": "v20261211_staff_global_role.py",
        "purpose_table": "roles",
        "purpose_constraint": "ck_roles_key",
    },
    # Seed default global roles (customer, staff) as data rows in the roles table.
    "f03866d88101": {
        "down_revision": "v20261211_staff_role",
        "filename": "f03866d88101_seed_default_global_roles.py",
        "purpose_table": "roles",
        "purpose_constraint": "",
    },
    # OTP encryption at rest: TestOtpCode.code widened to String(256) and
    # stored as Fernet ciphertext when AUTH_OTP_ENCRYPTION_KEY is provided.
    "t20261220testotp": {
        "down_revision": "f03866d88101",
        "filename": "t20261220_test_otp_codes.py",
        "purpose_table": "test_otp_codes",
        "purpose_constraint": "ck_test_otp_codes_expires_after_creation",
    },
    # Admin/staff first-login password change gate: additive flag on users.
    "pw_change_req": {
        "down_revision": "f03866d88101",
        "filename": "m20261221_password_change_required.py",
        "purpose_table": "users",
        "purpose_constraint": "password_change_required",
    },
    # Merge of the two f03866d88101 heads (password_change_required and
    # test_otp_codes). Schema no-op; resolves the multiple-head graph.
    "merge_pwchange_testotp": {
        "down_revision": ("pw_change_req", "t20261220testotp"),
        "filename": "z20261224_merge_pwchange_testotp_heads.py",
        "purpose_table": "users",
        "purpose_constraint": "password_change_required",
    },
}
PEER_BACKEND = Path(
    os.getenv("SOFRA_PEER_BACKEND", r"C:\dev\SOFRA-opencode\backend")
)
INTEGRATION_DIR = BACKEND_ROOT / "app" / "integration"

# Per-repository: an event this repo emits, and one the peer emits to it.
OUTBOUND_EVENT_TYPE = "payment.captured"
OUTBOUND_AMOUNT_KEY = "paid_amount"
INBOUND_EVENT_TYPE = "order.due_confirmed"
INBOUND_AMOUNT_KEY = "due_amount"
FOREIGN_EVENT_TYPE = INBOUND_EVENT_TYPE

# Existing product tables whose rows must remain byte-for-byte unchanged.
DOMAIN_TABLES = (
    "orders",
    "order_items",
    "promotions",
    "promotion_branches",
    "promotion_items",
    "promotion_categories",
    "promotion_redemptions",
    "loyalty_tiers",
    "loyalty_program_settings",
    "loyalty_accounts",
    "loyalty_ledger_entries",
    "loyalty_rewards",
    "payment_intents",
    "payment_webhook_events",
    "finance_journal_entries",
    "finance_journal_lines",
    "finance_ledger_audit",
    "finance_payment_intents",
    "finance_payment_attempts",
    "finance_payment_status_events",
    "finance_webhook_events",
    "finance_refunds",
    "finance_discount_allocations",
)

SECRET_OLD = b"phase1-test-key-old-not-a-production-secret"
SECRET_NEW = b"phase1-test-key-new-not-a-production-secret"


@dataclass(frozen=True)
class SignedMessage:
    envelope: contract.IntegrationEnvelope
    body: bytes
    headers: dict[str, str]


@pytest.fixture(scope="module")
def integration_engine():
    engine = create_test_database_engine(poolclass=NullPool)
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA IF EXISTS integration CASCADE"))
        connection.execute(text("CREATE SCHEMA integration"))
    models.IntegrationBase.metadata.create_all(
        engine, tables=list(models.integration_tables)
    )
    yield engine
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA IF EXISTS integration CASCADE"))
    engine.dispose()


@pytest.fixture(autouse=True)
def clean_integration_tables(integration_engine) -> None:
    """Keep each test deterministic, including threads that commit directly."""
    with integration_engine.begin() as connection:
        connection.execute(
            text(
                "TRUNCATE integration.integration_outbox, "
                "integration.integration_inbox, "
                "integration.integration_inbox_cursor RESTART IDENTITY CASCADE"
            )
        )


@pytest.fixture
def db_session(integration_engine):
    connection = integration_engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture
def keyring() -> security.KeyRing:
    moment = int(datetime.now(timezone.utc).timestamp())
    return security.KeyRing(
        [
            security.SigningKey("k-old", SECRET_OLD, moment - 1000, moment + 1000),
            security.SigningKey("k-new", SECRET_NEW, moment, None),
        ],
        active_kid="k-new",
    )


@pytest.fixture
def signer(keyring: security.KeyRing) -> security.Signer:
    return security.Signer(keyring)


@pytest.fixture
def verifier(keyring: security.KeyRing) -> security.Verifier:
    return security.Verifier(keyring)


@pytest.fixture
def mailbox() -> transport.Mailbox:
    return transport.Mailbox()


def _signed(
    signer: security.Signer,
    *,
    event_type: str | None = None,
    inbound: bool = False,
    sequence: int = 1,
    aggregate_id: str | None = None,
    event_id: str | None = None,
    idempotency_key: str | None = None,
    payload: dict[str, Any] | None = None,
    schema_version: int | None = None,
    now: int | None = None,
    source: str | None = None,
    target: str | None = None,
) -> SignedMessage:
    moment = now or int(datetime.now(timezone.utc).timestamp())
    aggregate = aggregate_id or str(uuid4())
    identifier = event_id or str(uuid4())
    amount_key = INBOUND_AMOUNT_KEY if inbound else OUTBOUND_AMOUNT_KEY
    envelope = contract.build_envelope(
        event_id=identifier,
        event_type=event_type
        or (INBOUND_EVENT_TYPE if inbound else OUTBOUND_EVENT_TYPE),
        sequence=sequence,
        aggregate_id=aggregate,
        correlation_id=f"corr-{identifier}",
        idempotency_key=idempotency_key or f"order:{aggregate}:due:v1",
        kid=signer._keyring.active_kid,  # noqa: SLF001 - test helper only
        occurred_at=datetime.fromtimestamp(moment, timezone.utc).isoformat(),
        payload=payload
        if payload is not None
        else {amount_key: contract.jod_amount("12.345")},
        source=source or (PEER if inbound else OWNER),  # type: ignore[arg-type]
        target=target or (OWNER if inbound else PEER),  # type: ignore[arg-type]
    )
    if schema_version is not None:
        envelope = envelope.model_copy(update={"schema_version": schema_version})
    body = contract.canonical_bytes(envelope)
    timestamp, kid, signature = signer.sign(body, now=moment)
    headers = {
        security.SIGNATURE_HEADER: security.signature_header(
            timestamp, kid, signature
        ),
        security.TIMESTAMP_HEADER: str(timestamp),
        security.EVENT_ID_HEADER: envelope.event_id,
    }
    return SignedMessage(envelope, body, headers)


def _load_peer(module_name: str):
    path = PEER_BACKEND / "app" / "integration" / f"{module_name}.py"
    assert path.is_file(), f"peer module missing: {path}"
    spec = importlib.util.spec_from_file_location(f"peer_{module_name}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------- contract ---


def test_contract_money_is_strict_three_decimal_text() -> None:
    assert contract.is_jod_amount(contract.jod_amount("12.345"))
    assert not contract.is_jod_amount({"amount": 12.345, "currency": "JOD"})
    assert not contract.is_jod_amount({"amount": "12.34", "currency": "JOD"})
    assert not contract.is_jod_amount({"amount": "12.345", "currency": "USD"})
    with pytest.raises(contract.ContractError):
        contract.jod_amount(12.3456)


def test_contract_registry_and_secret_rejection(signer: security.Signer) -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="not registered"):
        _signed(signer, event_type=FOREIGN_EVENT_TYPE, source=OWNER)
    with pytest.raises(contract.ContractError):
        _signed(signer, payload={"api_key": "must-never-be-logged"})


def test_contract_version_compatibility(signer: security.Signer) -> None:
    current = _signed(signer, inbound=True)
    assert contract.check_compatibility(current.envelope).compatible
    future = _signed(signer, inbound=True, schema_version=999)
    compatibility = contract.check_compatibility(future.envelope)
    assert not compatibility.compatible
    assert compatibility.reason == "unsupported_schema_version"
    from pydantic import ValidationError

    invalid = current.envelope.model_dump(mode="json")
    invalid["schema_version"] = 0
    with pytest.raises(ValidationError):
        contract.IntegrationEnvelope.model_validate(invalid)


# ------------------------------------------------------------------- HMAC ---


def test_hmac_valid_and_tampered_body(
    signer: security.Signer, verifier: security.Verifier
) -> None:
    message = _signed(signer)
    assert verifier.verify(message.body, message.headers) == "k-new"
    tampered = message.body.replace(b"12.345", b"99.999")
    assert tampered != message.body
    with pytest.raises(security.InvalidSignature):
        verifier.verify(tampered, message.headers)


def test_hmac_expired_and_future_timestamps() -> None:
    # A dedicated key with unlimited validity isolates timestamp-window
    # behaviour from the rotation fixture's key lifetimes.
    now = int(datetime.now(timezone.utc).timestamp())
    keys = security.KeyRing(
        [security.SigningKey("k-window", SECRET_NEW, 0, None)],
        active_kid="k-window",
    )
    window_signer = security.Signer(keys)
    window_verifier = security.Verifier(keys)
    old = _signed(window_signer, now=now - 1000)
    future = _signed(window_signer, now=now + 1000)
    with pytest.raises(security.ExpiredTimestamp):
        window_verifier.verify(old.body, old.headers, now=now)
    with pytest.raises(security.ExpiredTimestamp):
        window_verifier.verify(future.body, future.headers, now=now)


def test_hmac_replay_is_rejected(
    signer: security.Signer, verifier: security.Verifier
) -> None:
    message = _signed(signer)
    verifier.verify(message.body, message.headers)
    with pytest.raises(security.ReplayedMessage):
        verifier.verify(message.body, message.headers)


def test_hmac_key_rotation_overlap_and_revocation() -> None:
    base = int(datetime.now(timezone.utc).timestamp())
    keys = security.KeyRing(
        [security.SigningKey("k-old", SECRET_OLD, base - 100, base + 100)],
        active_kid="k-old",
    )
    signer = security.Signer(keys)
    body = b'{"event":"phase1"}'
    moment, kid, signature = signer.sign(body, now=base)
    headers = {
        security.SIGNATURE_HEADER: security.signature_header(moment, kid, signature)
    }
    verifier = security.Verifier(keys, tolerance_seconds=10000)
    assert verifier.verify(body, headers, now=base + 50) == "k-old"
    with pytest.raises(security.UnknownKey):
        verifier.verify(body, headers, now=base + 200)
    keys.add(security.SigningKey("k-next", SECRET_NEW, base + 150))
    keys.set_active("k-next")
    assert keys.active_kid == "k-next"
    with pytest.raises(ValueError):
        keys.revoke("k-next")


def test_hmac_unknown_kid_is_rejected(
    signer: security.Signer, verifier: security.Verifier
) -> None:
    message = _signed(signer)
    headers = dict(message.headers)
    headers[security.SIGNATURE_HEADER] = headers[
        security.SIGNATURE_HEADER
    ].replace("kid=k-new", "kid=k-missing")
    with pytest.raises(security.UnknownKey):
        verifier.verify(message.body, headers)


# ----------------------------------------------------------------- outbox ---


def test_outbox_enqueue_is_durable_and_idempotent(
    db_session: Session, signer: security.Signer
) -> None:
    message = _signed(signer)
    timestamp, _, signature = signer.sign(message.body)
    outbox.enqueue(
        db_session,
        owner=OWNER,
        envelope=message.envelope,
        body=message.body,
        timestamp=timestamp,
        signature=signature,
    )
    db_session.rollback()
    assert outbox.metrics(db_session, owner=OWNER)["pending"] == 0

    first = outbox.enqueue(
        db_session,
        owner=OWNER,
        envelope=message.envelope,
        body=message.body,
        timestamp=timestamp,
        signature=signature,
    )
    db_session.commit()
    duplicate = outbox.enqueue(
        db_session,
        owner=OWNER,
        envelope=message.envelope,
        body=message.body,
        timestamp=timestamp,
        signature=signature,
    )
    assert duplicate.id == first.id
    assert outbox.metrics(db_session, owner=OWNER)["pending"] == 1

    altered = message.envelope.model_copy(update={"event_id": str(uuid4())})
    with pytest.raises(outbox.IdempotencyConflict):
        outbox.enqueue(
            db_session,
            owner=OWNER,
            envelope=altered,
            body=contract.canonical_bytes(altered),
            timestamp=timestamp,
            signature=signature,
        )
    db_session.rollback()


def test_outbox_retry_backoff_and_dead_letter(
    db_session: Session, signer: security.Signer, mailbox: transport.Mailbox
) -> None:
    message = _signed(signer)
    timestamp, _, signature = signer.sign(message.body)
    outbox.enqueue(
        db_session,
        owner=OWNER,
        envelope=message.envelope,
        body=message.body,
        timestamp=timestamp,
        signature=signature,
    )
    db_session.commit()
    mailbox.set_policy(
        lambda target, msg, attempt: outbox.DeliveryResult(
            ok=False, error="simulated-disconnect", retryable=True
        )
    )
    peer_transport = transport.InMemoryTransport(mailbox, OWNER)
    moment = datetime.now(timezone.utc)
    for index in range(outbox.MAX_ATTEMPTS):
        counts = outbox.dispatch_batch(
            db_session,
            transport=peer_transport,
            owner=OWNER,
            worker_id=f"worker-{index}",
            now=moment + timedelta(days=index),
        )
        db_session.commit()
        assert counts["claimed"] == 1
        assert counts["delivered"] == 0
    row = db_session.execute(
        text("SELECT status, attempts FROM integration.integration_outbox")
    ).one()
    assert tuple(row) == ("dead_letter", outbox.MAX_ATTEMPTS)
    assert mailbox.count(PEER) == 0


def test_outbox_concurrent_dispatch_delivers_once(
    integration_engine, signer: security.Signer, mailbox: transport.Mailbox
) -> None:
    message = _signed(signer)
    timestamp, _, signature = signer.sign(message.body)
    setup = integration_engine.connect()
    setup_tx = setup.begin()
    setup_session = Session(bind=setup, join_transaction_mode="create_savepoint")
    outbox.enqueue(
        setup_session,
        owner=OWNER,
        envelope=message.envelope,
        body=message.body,
        timestamp=timestamp,
        signature=signature,
    )
    setup_session.commit()
    setup_tx.commit()
    setup_session.close()
    setup.close()

    barrier = threading.Barrier(2)
    errors: list[BaseException] = []

    def run(worker: str) -> None:
        try:
            connection = integration_engine.connect()
            transaction = connection.begin()
            session = Session(bind=connection, join_transaction_mode="create_savepoint")
            barrier.wait(timeout=20)
            outbox.dispatch_batch(
                session,
                transport=transport.InMemoryTransport(mailbox, OWNER),
                owner=OWNER,
                worker_id=worker,
            )
            session.commit()
            session.close()
            transaction.commit()
            connection.close()
        except BaseException as exc:  # pragma: no cover - surfaced via assert
            errors.append(exc)

    threads = [threading.Thread(target=run, args=(f"w-{i}",)) for i in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert not errors, errors
    assert mailbox.count(PEER) == 1


def test_outbox_service_restart_reclaims_stale_lock(
    db_session: Session, signer: security.Signer, mailbox: transport.Mailbox
) -> None:
    message = _signed(signer)
    timestamp, _, signature = signer.sign(message.body)
    row = outbox.enqueue(
        db_session,
        owner=OWNER,
        envelope=message.envelope,
        body=message.body,
        timestamp=timestamp,
        signature=signature,
    )
    db_session.flush()
    outbox.claim_batch(db_session, owner=OWNER, worker_id="dead-worker")
    row.locked_at = datetime.now(timezone.utc) - timedelta(minutes=10)
    db_session.commit()

    counts = outbox.dispatch_batch(
        db_session,
        transport=transport.InMemoryTransport(mailbox, OWNER),
        owner=OWNER,
        worker_id="restarted-worker",
    )
    db_session.commit()
    assert counts["delivered"] == 1
    assert row.status == "sent"
    assert row.attempts == 2
    assert mailbox.count(PEER) == 1


def test_outbox_stores_no_secret_material(
    db_session: Session, signer: security.Signer
) -> None:
    message = _signed(signer)
    timestamp, _, signature = signer.sign(message.body)
    row = outbox.enqueue(
        db_session,
        owner=OWNER,
        envelope=message.envelope,
        body=message.body,
        timestamp=timestamp,
        signature=signature,
    )
    assert SECRET_NEW.decode() not in row.body
    assert SECRET_NEW.decode() not in (row.last_error or "")
    assert row.body_sha256 == hashlib.sha256(message.body).hexdigest()


# ------------------------------------------------------------------ inbox ---


def test_inbox_dedupe_records_single_result(
    db_session: Session,
    signer: security.Signer,
    verifier: security.Verifier,
) -> None:
    calls: list[str] = []
    first = _signed(signer, inbound=True)
    first_timestamp = int(first.headers[security.TIMESTAMP_HEADER])
    second = _signed(
        signer,
        inbound=True,
        event_id=first.envelope.event_id,
        idempotency_key=first.envelope.idempotency_key,
        aggregate_id=first.envelope.aggregate_id,
        now=first_timestamp + 1,
    )
    for message in (first, second):
        result = inbox.receive(
            db_session,
            owner=OWNER,
            raw_body=message.body,
            headers=message.headers,
            verifier=verifier,
            handler=lambda env: _record(calls, env),
        )
        db_session.commit()
        assert result.duplicate is (message is second)
    assert calls == [first.envelope.event_id]
    assert inbox.metrics(db_session, owner=OWNER)["applied"] == 1


def _record(calls: list[str], envelope: contract.IntegrationEnvelope) -> dict[str, Any]:
    calls.append(envelope.event_id)
    return contract.record_only_handler(envelope)


def _seq_message(
    signer: security.Signer, aggregate: str, sequence: int
) -> SignedMessage:
    return _signed(
        signer,
        inbound=True,
        sequence=sequence,
        aggregate_id=aggregate,
        idempotency_key=f"order:{aggregate}:due:v{sequence}",
    )


def _sequence_handler(
    events: list[tuple[int, str]], lock: threading.Lock | None = None
) -> inbox.Handler:
    def handler(envelope: contract.IntegrationEnvelope) -> dict[str, Any]:
        item = (envelope.sequence, envelope.event_id)
        if lock is None:
            events.append(item)
        else:
            with lock:
                events.append(item)
        return contract.record_only_handler(envelope)

    return handler


def test_inbox_gap_is_deferred_and_drained_in_order(
    db_session: Session,
    signer: security.Signer,
    verifier: security.Verifier,
) -> None:
    aggregate = str(uuid4())
    second = _seq_message(signer, aggregate, 2)
    first = _seq_message(signer, aggregate, 1)
    events: list[tuple[int, str]] = []

    deferred = inbox.receive(
        db_session,
        owner=OWNER,
        raw_body=second.body,
        headers=second.headers,
        verifier=verifier,
        handler=_sequence_handler(events),
    )
    db_session.commit()
    assert deferred.status == "deferred"
    assert events == []
    cursor = db_session.scalar(
        select(models.IntegrationInboxCursor)
        .where(models.IntegrationInboxCursor.aggregate_id == aggregate)
    )
    assert cursor is not None
    assert cursor.last_sequence == 0
    assert cursor.highest_seen_sequence == 2
    assert cursor.gap_detected_at is not None

    applied = inbox.receive(
        db_session,
        owner=OWNER,
        raw_body=first.body,
        headers=first.headers,
        verifier=verifier,
        handler=_sequence_handler(events),
    )
    db_session.commit()
    assert applied.status == "applied"
    assert [sequence for sequence, _ in events] == [1, 2]
    db_session.refresh(cursor)
    assert cursor.last_sequence == 2
    assert cursor.highest_seen_sequence == 2
    assert cursor.gap_detected_at is None
    assert inbox.metrics(db_session, owner=OWNER)["deferred"] == 0
    assert inbox.metrics(db_session, owner=OWNER)["applied"] == 2


def test_inbox_in_order_events_apply_normally(
    db_session: Session,
    signer: security.Signer,
    verifier: security.Verifier,
) -> None:
    aggregate = str(uuid4())
    events: list[tuple[int, str]] = []
    for sequence in (1, 2, 3):
        message = _seq_message(signer, aggregate, sequence)
        result = inbox.receive(
            db_session,
            owner=OWNER,
            raw_body=message.body,
            headers=message.headers,
            verifier=verifier,
            handler=_sequence_handler(events),
        )
        db_session.commit()
        assert result.status == "applied"
    assert [sequence for sequence, _ in events] == [1, 2, 3]


def test_inbox_duplicate_deferred_event_is_not_reapplied(
    db_session: Session,
    signer: security.Signer,
    verifier: security.Verifier,
) -> None:
    aggregate = str(uuid4())
    second = _seq_message(signer, aggregate, 2)
    first = _seq_message(signer, aggregate, 1)
    events: list[tuple[int, str]] = []

    assert inbox.receive(
        db_session,
        owner=OWNER,
        raw_body=second.body,
        headers=second.headers,
        verifier=verifier,
        handler=_sequence_handler(events),
    ).status == "deferred"
    db_session.commit()

    duplicate = inbox.receive(
        db_session,
        owner=OWNER,
        raw_body=second.body,
        headers=second.headers,
        verifier=security.Verifier(
            security.KeyRing(
                [security.SigningKey("k-new", SECRET_NEW, 0, None)], "k-new"
            )
        ),
        handler=_sequence_handler(events),
    )
    db_session.commit()
    assert duplicate.duplicate is True
    assert duplicate.status == "deferred"
    assert events == []

    assert inbox.receive(
        db_session,
        owner=OWNER,
        raw_body=first.body,
        headers=first.headers,
        verifier=verifier,
        handler=_sequence_handler(events),
    ).status == "applied"
    db_session.commit()
    assert [sequence for sequence, _ in events] == [1, 2]
    assert inbox.metrics(db_session, owner=OWNER)["applied"] == 2


def test_inbox_duplicate_applied_event_is_not_reapplied(
    db_session: Session,
    signer: security.Signer,
    verifier: security.Verifier,
) -> None:
    aggregate = str(uuid4())
    message = _seq_message(signer, aggregate, 1)
    events: list[tuple[int, str]] = []
    first = inbox.receive(
        db_session,
        owner=OWNER,
        raw_body=message.body,
        headers=message.headers,
        verifier=verifier,
        handler=_sequence_handler(events),
    )
    db_session.commit()
    assert first.status == "applied"

    duplicate = inbox.receive(
        db_session,
        owner=OWNER,
        raw_body=message.body,
        headers=message.headers,
        verifier=security.Verifier(
            security.KeyRing(
                [security.SigningKey("k-new", SECRET_NEW, 0, None)], "k-new"
            )
        ),
        handler=_sequence_handler(events),
    )
    db_session.commit()
    assert duplicate.duplicate is True
    assert duplicate.status == "applied"
    assert [sequence for sequence, _ in events] == [1]
    assert inbox.metrics(db_session, owner=OWNER)["applied"] == 1


def test_inbox_three_gap_drains_in_order(
    db_session: Session,
    signer: security.Signer,
    verifier: security.Verifier,
) -> None:
    aggregate = str(uuid4())
    events: list[tuple[int, str]] = []
    for sequence in (3, 1, 2):
        message = _seq_message(signer, aggregate, sequence)
        result = inbox.receive(
            db_session,
            owner=OWNER,
            raw_body=message.body,
            headers=message.headers,
            verifier=verifier,
            handler=_sequence_handler(events),
        )
        db_session.commit()
        if sequence == 3:
            assert result.status == "deferred"
        else:
            assert result.status == "applied"
    assert [sequence for sequence, _ in events] == [1, 2, 3]


def test_inbox_persistent_gap_is_observable_and_retryable(
    db_session: Session,
    signer: security.Signer,
    verifier: security.Verifier,
) -> None:
    aggregate = str(uuid4())
    moment = datetime.now(timezone.utc)
    second = _seq_message(signer, aggregate, 2)
    first = _seq_message(signer, aggregate, 1)
    events: list[tuple[int, str]] = []

    assert inbox.receive(
        db_session,
        owner=OWNER,
        raw_body=second.body,
        headers=second.headers,
        verifier=verifier,
        handler=_sequence_handler(events),
        now=moment,
    ).status == "deferred"
    db_session.commit()

    counts = inbox.retry_deferred(
        db_session,
        owner=OWNER,
        verifier=verifier,
        handler=_sequence_handler(events),
        now=moment + timedelta(hours=2),
    )
    db_session.commit()
    assert counts["retried"] == 1
    assert counts["deferred"] == 1
    row = db_session.scalar(
        select(models.IntegrationInbox).where(
            models.IntegrationInbox.aggregate_id == aggregate,
            models.IntegrationInbox.sequence == 2,
        )
    )
    assert row is not None
    assert row.status == "dead_letter"
    assert (row.last_error or "").startswith(inbox.GAP_UNRESOLVED_PREFIX)
    assert row.raw_body  # retained for audit and retry
    cursor = db_session.scalar(
        select(models.IntegrationInboxCursor).where(
            models.IntegrationInboxCursor.aggregate_id == aggregate
        )
    )
    assert cursor is not None and cursor.last_sequence == 0
    assert events == []

    applied = inbox.receive(
        db_session,
        owner=OWNER,
        raw_body=first.body,
        headers=first.headers,
        verifier=verifier,
        handler=_sequence_handler(events),
    )
    db_session.commit()
    assert applied.status == "applied"
    assert [sequence for sequence, _ in events] == [1, 2]
    db_session.refresh(cursor)
    assert cursor.last_sequence == 2
    assert cursor.gap_detected_at is None


def test_inbox_stale_sequence_with_different_event_is_conflict(
    db_session: Session,
    signer: security.Signer,
    verifier: security.Verifier,
) -> None:
    aggregate = str(uuid4())
    events: list[tuple[int, str]] = []
    first = _seq_message(signer, aggregate, 1)
    second = _seq_message(signer, aggregate, 2)
    stale = _signed(
        signer,
        inbound=True,
        sequence=1,
        aggregate_id=aggregate,
        idempotency_key=f"order:{aggregate}:due:stale",
    )
    assert inbox.receive(
        db_session,
        owner=OWNER,
        raw_body=first.body,
        headers=first.headers,
        verifier=verifier,
        handler=_sequence_handler(events),
    ).status == "applied"
    assert inbox.receive(
        db_session,
        owner=OWNER,
        raw_body=second.body,
        headers=second.headers,
        verifier=verifier,
        handler=_sequence_handler(events),
    ).status == "applied"
    result = inbox.receive(
        db_session,
        owner=OWNER,
        raw_body=stale.body,
        headers=stale.headers,
        verifier=verifier,
        handler=_sequence_handler(events),
    )
    db_session.commit()
    assert result.status == "conflict"
    assert [sequence for sequence, _ in events] == [1, 2]
    assert inbox.metrics(db_session, owner=OWNER)["conflict"] == 0


def test_inbox_sequence_conflict_is_recorded_safely(
    db_session: Session,
    signer: security.Signer,
    verifier: security.Verifier,
) -> None:
    aggregate = str(uuid4())
    first = _seq_message(signer, aggregate, 1)
    conflicting = _signed(
        signer,
        inbound=True,
        sequence=1,
        aggregate_id=aggregate,
        idempotency_key=f"order:{aggregate}:due:conflict",
    )
    events: list[tuple[int, str]] = []
    assert inbox.receive(
        db_session,
        owner=OWNER,
        raw_body=first.body,
        headers=first.headers,
        verifier=verifier,
        handler=_sequence_handler(events),
    ).status == "applied"
    conflict = inbox.receive(
        db_session,
        owner=OWNER,
        raw_body=conflicting.body,
        headers=conflicting.headers,
        verifier=security.Verifier(
            security.KeyRing(
                [security.SigningKey("k-new", SECRET_NEW, 0, None)], "k-new"
            )
        ),
        handler=_sequence_handler(events),
    )
    db_session.commit()
    assert conflict.status == "conflict"
    assert [sequence for sequence, _ in events] == [1]
    row = db_session.scalar(
        select(models.IntegrationInbox).where(
            models.IntegrationInbox.event_id == first.envelope.event_id
        )
    )
    assert row is not None and row.conflict_count == 1
    assert "sequence_conflict" in (row.last_error or "")


def test_inbox_gap_bounds_are_enforced(
    db_session: Session,
    signer: security.Signer,
    verifier: security.Verifier,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(inbox, "MAX_SEQUENCE_GAP", 2)
    aggregate = str(uuid4())
    events: list[tuple[int, str]] = []
    too_far = _seq_message(signer, aggregate, 4)
    result = inbox.receive(
        db_session,
        owner=OWNER,
        raw_body=too_far.body,
        headers=too_far.headers,
        verifier=verifier,
        handler=_sequence_handler(events),
    )
    db_session.commit()
    assert result.status == "dead_letter"
    assert result.reason == "gap_too_large"
    assert events == []
    assert inbox.metrics(db_session, owner=OWNER)["deferred"] == 0


def test_inbox_incompatible_version_is_quarantined(
    db_session: Session,
    signer: security.Signer,
    verifier: security.Verifier,
) -> None:
    message = _signed(signer, inbound=True, schema_version=999)
    called: list[str] = []
    result = inbox.receive(
        db_session,
        owner=OWNER,
        raw_body=message.body,
        headers=message.headers,
        verifier=verifier,
        handler=lambda env: _record(called, env),
    )
    db_session.commit()
    assert result.status == "incompatible"
    assert called == []
    assert inbox.metrics(db_session, owner=OWNER)["incompatible"] == 1


def test_inbox_concurrent_processing_has_single_effect(
    integration_engine,
    signer: security.Signer,
    verifier: security.Verifier,
) -> None:
    first = _signed(signer, inbound=True)
    first_timestamp = int(first.headers[security.TIMESTAMP_HEADER])
    second = _signed(
        signer,
        inbound=True,
        event_id=first.envelope.event_id,
        idempotency_key=first.envelope.idempotency_key,
        aggregate_id=first.envelope.aggregate_id,
        now=first_timestamp + 1,
    )
    barrier = threading.Barrier(2)
    errors: list[BaseException] = []
    lock = threading.Lock()
    effects: list[str] = []

    def run(message: SignedMessage) -> None:
        try:
            connection = integration_engine.connect()
            transaction = connection.begin()
            session = Session(bind=connection, join_transaction_mode="create_savepoint")
            barrier.wait(timeout=20)
            inbox.receive(
                session,
                owner=OWNER,
                raw_body=message.body,
                headers=message.headers,
                verifier=security.Verifier(
                    security.KeyRing(
                        [
                            security.SigningKey(
                                "k-new", SECRET_NEW, 0, None
                            )
                        ],
                        active_kid="k-new",
                    )
                ),
                handler=lambda env: _record_under_lock(lock, effects, env),
            )
            session.commit()
            session.close()
            transaction.commit()
            connection.close()
        except BaseException as exc:  # pragma: no cover - surfaced via assert
            errors.append(exc)

    threads = [
        threading.Thread(target=run, args=(message,))
        for message in (first, second)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert not errors, errors
    assert effects == [first.envelope.event_id]


def _record_under_lock(
    lock: threading.Lock,
    effects: list[str],
    envelope: contract.IntegrationEnvelope,
) -> dict[str, Any]:
    with lock:
        effects.append(envelope.event_id)
    return contract.record_only_handler(envelope)


def test_inbox_failed_handler_is_retried(
    db_session: Session,
    signer: security.Signer,
    verifier: security.Verifier,
) -> None:
    message = _signed(signer, inbound=True)
    attempts = {"count": 0}

    def flaky(envelope: contract.IntegrationEnvelope) -> dict[str, Any]:
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise RuntimeError("temporary-handler-failure")
        return contract.record_only_handler(envelope)

    first = inbox.receive(
        db_session,
        owner=OWNER,
        raw_body=message.body,
        headers=message.headers,
        verifier=verifier,
        handler=flaky,
    )
    db_session.commit()
    assert first.status == "failed"

    counts = inbox.retry_failed(
        db_session,
        owner=OWNER,
        verifier=verifier,
        handler=flaky,
        now=datetime.now(timezone.utc) + timedelta(days=1),
    )
    db_session.commit()
    assert counts == {"retried": 1, "applied": 1, "failed": 0}
    assert inbox.metrics(db_session, owner=OWNER)["applied"] == 1


def test_inbox_retry_reverifies_stored_signature_and_body(
    db_session: Session,
    signer: security.Signer,
    verifier: security.Verifier,
) -> None:
    message = _signed(signer, inbound=True)
    attempts = {"count": 0}

    def flaky(envelope: contract.IntegrationEnvelope) -> dict[str, Any]:
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise RuntimeError("temporary-handler-failure")
        return contract.record_only_handler(envelope)

    first = inbox.receive(
        db_session,
        owner=OWNER,
        raw_body=message.body,
        headers=message.headers,
        verifier=verifier,
        handler=flaky,
    )
    db_session.commit()
    assert first.status == "failed"

    retry_time = datetime.now(timezone.utc) + timedelta(days=1)
    row = db_session.get(models.IntegrationInbox, first.row_id)
    assert row is not None and row.signature_header
    row.signature_header = row.signature_header.replace("v1=", "v1=0", 1)
    db_session.flush()
    with pytest.raises(security.InvalidSignature):
        inbox.retry_failed(
            db_session,
            owner=OWNER,
            verifier=verifier,
            handler=flaky,
            now=retry_time,
        )
    db_session.rollback()

    row = db_session.get(models.IntegrationInbox, first.row_id)
    assert row is not None
    row.raw_body = message.body.replace(b"12.345", b"77.777").decode("utf-8")
    db_session.flush()
    with pytest.raises(inbox.InboxError, match="stored body digest mismatch"):
        inbox.retry_failed(
            db_session,
            owner=OWNER,
            verifier=verifier,
            handler=flaky,
            now=retry_time,
        )
    db_session.rollback()


def test_inbox_signature_failure_creates_no_row(
    db_session: Session,
    signer: security.Signer,
    verifier: security.Verifier,
) -> None:
    message = _signed(signer, inbound=True)
    tampered = message.body.replace(b"12.345", b"77.777")
    with pytest.raises(security.InvalidSignature):
        inbox.receive(
            db_session,
            owner=OWNER,
            raw_body=tampered,
            headers=message.headers,
            verifier=verifier,
            handler=contract.record_only_handler,
        )
    assert inbox.metrics(db_session, owner=OWNER)["received"] == 0


def test_inbox_concurrent_same_aggregate_applies_in_order(
    integration_engine, signer: security.Signer
) -> None:
    aggregate = str(uuid4())
    messages = [
        _seq_message(signer, aggregate, sequence) for sequence in range(20, 0, -1)
    ]
    barrier = threading.Barrier(len(messages))
    errors: list[BaseException] = []
    events: list[tuple[int, str]] = []
    lock = threading.Lock()

    def run(message: SignedMessage) -> None:
        try:
            # Synchronize before taking a pooled connection; holding 20
            # connections while waiting would deadlock the default QueuePool.
            barrier.wait(timeout=30)
            connection = integration_engine.connect()
            transaction = connection.begin()
            session = Session(bind=connection, join_transaction_mode="create_savepoint")
            inbox.receive(
                session,
                owner=OWNER,
                raw_body=message.body,
                headers=message.headers,
                verifier=security.Verifier(
                    security.KeyRing(
                        [security.SigningKey("k-new", SECRET_NEW, 0, None)],
                        "k-new",
                    )
                ),
                handler=_sequence_handler(events, lock),
            )
            session.commit()
            session.close()
            transaction.commit()
            connection.close()
        except BaseException as exc:  # pragma: no cover - surfaced via assert
            errors.append(exc)

    threads = [threading.Thread(target=run, args=(message,)) for message in messages]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert not errors, errors
    assert [sequence for sequence, _ in events] == list(range(1, 21))

    with integration_engine.connect() as connection:
        last = connection.execute(
            text(
                "SELECT last_sequence FROM integration.integration_inbox_cursor "
                "WHERE aggregate_id = :aggregate"
            ),
            {"aggregate": aggregate},
        ).scalar()
        applied = connection.execute(
            text(
                "SELECT count(*) FROM integration.integration_inbox "
                "WHERE aggregate_id = :aggregate AND status = 'applied'"
            ),
            {"aggregate": aggregate},
        ).scalar()
    assert last == 20
    assert applied == 20


def test_inbox_handler_failure_does_not_advance_cursor(
    db_session: Session,
    signer: security.Signer,
    verifier: security.Verifier,
) -> None:
    aggregate = str(uuid4())
    first = _seq_message(signer, aggregate, 1)
    second = _seq_message(signer, aggregate, 2)
    events: list[tuple[int, str]] = []
    attempts = {"count": 0}

    def flaky(envelope: contract.IntegrationEnvelope) -> dict[str, Any]:
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise RuntimeError("temporary-handler-failure")
        return _sequence_handler(events)(envelope)

    failed = inbox.receive(
        db_session,
        owner=OWNER,
        raw_body=first.body,
        headers=first.headers,
        verifier=verifier,
        handler=flaky,
    )
    db_session.commit()
    assert failed.status == "failed"

    assert inbox.receive(
        db_session,
        owner=OWNER,
        raw_body=second.body,
        headers=second.headers,
        verifier=verifier,
        handler=flaky,
    ).status == "deferred"
    db_session.commit()
    cursor = db_session.scalar(
        select(models.IntegrationInboxCursor).where(
            models.IntegrationInboxCursor.aggregate_id == aggregate
        )
    )
    assert cursor is not None and cursor.last_sequence == 0

    counts = inbox.retry_failed(
        db_session,
        owner=OWNER,
        verifier=verifier,
        handler=flaky,
        now=datetime.now(timezone.utc) + timedelta(days=1),
    )
    db_session.commit()
    assert counts["applied"] == 1
    assert [sequence for sequence, _ in events] == [1, 2]
    db_session.refresh(cursor)
    assert cursor.last_sequence == 2


def test_inbox_restart_preserves_deferred_rows(
    integration_engine, signer: security.Signer
) -> None:
    aggregate = str(uuid4())
    second = _seq_message(signer, aggregate, 2)
    first = _seq_message(signer, aggregate, 1)

    connection = integration_engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    result = inbox.receive(
        session,
        owner=OWNER,
        raw_body=second.body,
        headers=second.headers,
        verifier=security.Verifier(
            security.KeyRing(
                [security.SigningKey("k-new", SECRET_NEW, 0, None)], "k-new"
            )
        ),
        handler=contract.record_only_handler,
    )
    session.commit()
    session.close()
    transaction.commit()
    connection.close()
    assert result.status == "deferred"

    events: list[tuple[int, str]] = []
    connection = integration_engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    result = inbox.receive(
        session,
        owner=OWNER,
        raw_body=first.body,
        headers=first.headers,
        verifier=security.Verifier(
            security.KeyRing(
                [security.SigningKey("k-new", SECRET_NEW, 0, None)], "k-new"
            )
        ),
        handler=_sequence_handler(events),
    )
    session.commit()
    session.close()
    transaction.commit()
    connection.close()
    assert result.status == "applied"
    assert [sequence for sequence, _ in events] == [1, 2]

    with integration_engine.connect() as connection:
        last = connection.execute(
            text(
                "SELECT last_sequence FROM integration.integration_inbox_cursor "
                "WHERE aggregate_id = :aggregate"
            ),
            {"aggregate": aggregate},
        ).scalar()
    assert last == 2


def test_inbox_different_aggregate_is_independent(
    db_session: Session,
    signer: security.Signer,
    verifier: security.Verifier,
) -> None:
    blocked = str(uuid4())
    free = str(uuid4())
    events: list[tuple[int, str]] = []
    blocked_message = _seq_message(signer, blocked, 5)
    free_message = _seq_message(signer, free, 1)

    assert inbox.receive(
        db_session,
        owner=OWNER,
        raw_body=blocked_message.body,
        headers=blocked_message.headers,
        verifier=verifier,
        handler=_sequence_handler(events),
    ).status == "deferred"
    result = inbox.receive(
        db_session,
        owner=OWNER,
        raw_body=free_message.body,
        headers=free_message.headers,
        verifier=verifier,
        handler=_sequence_handler(events),
    )
    db_session.commit()
    assert result.status == "applied"
    assert [sequence for sequence, _ in events] == [1]
    cursors = db_session.scalars(
        select(models.IntegrationInboxCursor).order_by(
            models.IntegrationInboxCursor.aggregate_id
        )
    ).all()
    by_aggregate = {cursor.aggregate_id: cursor for cursor in cursors}
    assert by_aggregate[blocked].last_sequence == 0
    assert by_aggregate[free].last_sequence == 1


# -------------------------------------------------------- cross-repository ---


def test_peer_to_local_exchange(signer: security.Signer, db_session: Session) -> None:
    peer_contract = _load_peer("contract")
    peer_security = _load_peer("security")
    moment = int(datetime.now(timezone.utc).timestamp())
    aggregate = str(uuid4())
    peer_envelope = peer_contract.build_envelope(
        event_id=str(uuid4()),
        event_type=INBOUND_EVENT_TYPE,
        sequence=1,
        aggregate_id=aggregate,
        correlation_id=f"corr-{aggregate}",
        idempotency_key=f"order:{aggregate}:due:v1",
        kid="k-new",
        occurred_at=datetime.fromtimestamp(moment, timezone.utc).isoformat(),
        payload={INBOUND_AMOUNT_KEY: peer_contract.jod_amount("9.876")},
        source=PEER,
        target=OWNER,
    )
    assert peer_contract.LOCAL_SOURCE == PEER
    assert contract.check_compatibility(peer_envelope).compatible
    body = peer_contract.canonical_bytes(peer_envelope)
    timestamp, kid, signature = signer.sign(body, now=moment)
    headers = {
        security.SIGNATURE_HEADER: security.signature_header(
            timestamp, kid, signature
        )
    }
    shared_keys = security.KeyRing(
        [security.SigningKey("k-new", SECRET_NEW, 0, None)], "k-new"
    )
    local_verifier = security.Verifier(shared_keys)
    peer_verifier = peer_security.Verifier(
        peer_security.KeyRing(
            [peer_security.SigningKey("k-new", SECRET_NEW, 0, None)], "k-new"
        )
    )
    assert local_verifier.verify(body, headers, now=moment) == "k-new"
    assert peer_verifier.verify(body, headers, now=moment) == "k-new"
    assert contract.parse_envelope(body).event_id == peer_envelope.event_id

    result = inbox.receive(
        db_session,
        owner=OWNER,
        raw_body=body,
        headers=headers,
        verifier=security.Verifier(shared_keys),
        handler=contract.record_only_handler,
    )
    db_session.commit()
    assert result.status == "applied"
    assert result.reason is None


def test_local_to_peer_exchange(signer: security.Signer) -> None:
    peer_contract = _load_peer("contract")
    peer_security = _load_peer("security")
    message = _signed(
        signer, payload={OUTBOUND_AMOUNT_KEY: contract.jod_amount("4.321")}
    )
    timestamp, kid, signature = signer.sign(message.body)
    headers = {
        security.SIGNATURE_HEADER: security.signature_header(
            timestamp, kid, signature
        )
    }
    parsed = peer_contract.parse_envelope(message.body)
    assert parsed.schema_version == peer_contract.SCHEMA_VERSION
    assert peer_contract.check_compatibility(parsed).compatible
    peer_verifier = peer_security.Verifier(
        peer_security.KeyRing(
            [peer_security.SigningKey("k-new", SECRET_NEW, 0, None)], "k-new"
        )
    )
    assert peer_verifier.verify(message.body, headers) == "k-new"
    assert parsed.payload[OUTBOUND_AMOUNT_KEY]["amount"] == "4.321"


def test_future_migration_design_is_safe() -> None:
    design = (
        BACKEND_ROOT / "docs" / "phase1_future_migrations.md"
    ).read_text(encoding="utf-8")
    assert "op.create_schema(" not in design
    assert "CREATE SCHEMA IF NOT EXISTS integration" in design
    assert "GRANT USAGE ON SCHEMA integration" in design
    assert "ON TABLE" in design
    assert "pg_roles" in design
    assert "count(*)" in design
    assert "deferred" in design
    assert "conflict_count" in design
    assert "gap_detected_at" in design


def test_alembic_head_unchanged_and_no_integration_revision() -> None:
    """Lock the Phase 1 baseline; allow only reviewed non-Phase-1 extensions."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    script = ScriptDirectory.from_config(
        Config(str(BACKEND_ROOT / "alembic.ini"))
    )
    listed = list(script.walk_revisions())
    assert len({revision.revision for revision in listed}) == len(listed)
    revisions = {revision.revision: revision for revision in listed}
    assert (
        sum(1 for revision in revisions.values() if revision.down_revision is None)
        == 1
    )

    for revision_id, (down_revision, filename) in BASELINE_REVISIONS.items():
        assert revision_id in revisions, f"baseline revision removed: {revision_id}"
        revision = revisions[revision_id]
        assert revision.down_revision == down_revision, (
            f"baseline revision re-parented: {revision_id}"
        )
        assert Path(revision.path).name == filename, (
            f"baseline revision renamed: {revision_id}"
        )

    extras = set(revisions) - set(BASELINE_REVISIONS)
    assert extras == set(APPROVED_EXTERNAL_REVISIONS), (
        "unapproved Alembic revision(s): "
        f"{sorted(extras - set(APPROVED_EXTERNAL_REVISIONS))}"
    )

    phase1_markers = (
        "integration.integration_outbox",
        "integration.integration_inbox",
        "integration.integration_inbox_cursor",
        "create schema if not exists integration",
    )
    for revision in revisions.values():
        assert callable(getattr(revision.module, "upgrade", None))
        assert callable(getattr(revision.module, "downgrade", None))
        source = Path(revision.path).read_text(encoding="utf-8").lower()
        for marker in phase1_markers:
            assert marker not in source, (
                f"Phase 1 marker {marker!r} in revision {revision.revision}"
            )

    for revision_id, spec in APPROVED_EXTERNAL_REVISIONS.items():
        revision = revisions[revision_id]
        assert revision.down_revision == spec["down_revision"]
        assert Path(revision.path).name == spec["filename"]
        assert not revision.branch_labels
        assert not getattr(revision.module, "depends_on", None)
        source = Path(revision.path).read_text(encoding="utf-8")
        assert spec["purpose_table"] in source
        assert spec["purpose_constraint"] in source

    approved_parents: set[str] = set()
    for spec in APPROVED_EXTERNAL_REVISIONS.values():
        down = spec["down_revision"]
        if isinstance(down, (tuple, list)):
            approved_parents.update(str(item) for item in down)
        elif down is not None:
            approved_parents.add(str(down))
    expected_heads = sorted(
        revision_id
        for revision_id in APPROVED_EXTERNAL_REVISIONS
        if revision_id not in approved_parents
    ) or [EXPECTED_HEAD]
    assert sorted(script.get_heads()) == sorted(expected_heads)


# ------------------------------------------------------- domain isolation ---


def test_integration_package_has_no_domain_writers() -> None:
    forbidden = (
        "app.services.orders",
        "app.services.promotions",
        "app.services.loyalty",
        "app.services.finance",
        "app.models.orders",
    )
    for path in INTEGRATION_DIR.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                assert not any(
                    node.module == item or node.module.startswith(item + ".")
                    for item in forbidden
                ), f"forbidden domain import in {path.name}: {node.module}"


def test_full_flow_leaves_product_tables_untouched(
    db_session: Session,
    signer: security.Signer,
    verifier: security.Verifier,
    mailbox: transport.Mailbox,
) -> None:
    def snapshot() -> dict[str, tuple[int, str]]:
        result: dict[str, tuple[int, str]] = {}
        for table in DOMAIN_TABLES:
            exists = db_session.scalar(
                text(
                    "SELECT count(*) FROM information_schema.tables "
                    "WHERE table_schema = 'public' AND table_name = :name"
                ),
                {"name": table},
            )
            if not exists:
                continue
            count, digest = db_session.execute(
                text(
                    "SELECT count(*)::int, "
                    "md5(coalesce(string_agg(snapshot, chr(10) "
                    "ORDER BY snapshot), '')) "
                    "FROM (SELECT row_to_json(t)::text AS snapshot "
                    f"FROM public.{table} t) AS rows"
                )
            ).one()
            result[table] = (int(count), str(digest))
        return result

    before = snapshot()
    message = _signed(signer)
    inbound = _signed(signer, inbound=True)
    timestamp, _, signature = signer.sign(message.body)
    outbox.enqueue(
        db_session,
        owner=OWNER,
        envelope=message.envelope,
        body=message.body,
        timestamp=timestamp,
        signature=signature,
    )
    db_session.commit()
    outbox.dispatch_batch(
        db_session,
        transport=transport.InMemoryTransport(mailbox, OWNER),
        owner=OWNER,
        worker_id="isolation-worker",
    )
    inbox.receive(
        db_session,
        owner=OWNER,
        raw_body=inbound.body,
        headers=inbound.headers,
        verifier=verifier,
        handler=contract.record_only_handler,
    )
    db_session.commit()
    assert snapshot() == before
    assert mailbox.count(PEER) == 1
    assert outbox.metrics(db_session, owner=OWNER)["sent"] == 1
    assert inbox.metrics(db_session, owner=OWNER)["applied"] == 1
