"""Phase 2 receiver, worker, resilience, gates and cross-repo mock tests.

Everything runs on the disposable PostgreSQL cluster from
``tests/ephemeral_postgres.py`` and the Phase 1 ``integration`` schema. No
socket, provider, PayTabs credential, shared database, application startup hook
or real webhook is used. The peer repository's modules are read from disk only.
"""

from __future__ import annotations

import ast
import importlib.util
import os
import sys
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.pool import NullPool
from sqlalchemy.orm import Session

from app.db.session import create_test_database_engine
from app.integration import (
    contract,
    financial_gates,
    inbox,
    key_management,
    models,
    observability,
    outbox,
    receiver,
    runtime_config,
    security,
    transport,
    worker,
)

BACKEND_ROOT = Path(__file__).resolve().parents[1]
INTEGRATION_DIR = BACKEND_ROOT / "app" / "integration"
PEER_BACKEND = Path(
    os.getenv("SOFRA_PEER_BACKEND", r"C:\dev\SOFRA-opencode\backend")
)

OWNER = "freebuff"
PEER = "opencode"
OUTBOUND_EVENT_TYPE = "payment.captured"
OUTBOUND_AMOUNT_KEY = "paid_amount"
INBOUND_EVENT_TYPE = "order.due_confirmed"
INBOUND_AMOUNT_KEY = "due_amount"
KID_NEW = "k-new"
KID_UNKNOWN = "k-unknown"
SECRET = b"phase2-test-secret-marker-never-log-9f3a"
SECRET_MARKER = SECRET.decode()

DOMAIN_TABLES = (
    "orders",
    "order_items",
    "promotions",
    "promotion_redemptions",
    "loyalty_accounts",
    "loyalty_ledger_entries",
    "payment_intents",
    "payment_webhook_events",
    "finance_journal_entries",
    "finance_journal_lines",
    "finance_payment_intents",
    "finance_refunds",
)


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
def managed_keyring() -> key_management.ManagedKeyRing:
    moment = int(datetime.now(timezone.utc).timestamp())
    return key_management.ManagedKeyRing(
        [
            key_management.KeyDescriptor(KID_NEW, SECRET, moment - 100_000, None),
        ],
        active_kid=KID_NEW,
    )


@pytest.fixture
def signer(managed_keyring: key_management.ManagedKeyRing) -> security.Signer:
    return managed_keyring.signer()


@pytest.fixture
def verifier(
    managed_keyring: key_management.ManagedKeyRing,
) -> security.Verifier:
    return managed_keyring.verifier()


@pytest.fixture
def mailbox() -> transport.Mailbox:
    return transport.Mailbox()


@pytest.fixture
def observer() -> observability.Phase2Observer:
    return observability.Phase2Observer()


@pytest.fixture
def active_config() -> runtime_config.Phase2Config:
    return runtime_config.Phase2Config(
        owner=OWNER, enabled=True, receiver_enabled=True, worker_enabled=True
    )


def _payload(event_type: str) -> dict[str, Any]:
    if event_type == "refund.succeeded":
        return {
            "refund_amount": contract.jod_amount("1.000"),
            "cumulative_refunded_amount": contract.jod_amount("1.000"),
            "remaining_refundable_amount": contract.jod_amount("0.000"),
        }
    if event_type == INBOUND_EVENT_TYPE:
        return {INBOUND_AMOUNT_KEY: contract.jod_amount("12.345")}
    if event_type == OUTBOUND_EVENT_TYPE:
        return {OUTBOUND_AMOUNT_KEY: contract.jod_amount("12.345")}
    return {"reason": "record_only"}


def _signed(
    signer: security.Signer,
    *,
    inbound: bool = True,
    event_type: str | None = None,
    sequence: int = 1,
    aggregate_id: str | None = None,
    event_id: str | None = None,
    idempotency_key: str | None = None,
    payload: dict[str, Any] | None = None,
    kid: str = KID_NEW,
    now: int | None = None,
) -> SignedMessage:
    moment = now or int(datetime.now(timezone.utc).timestamp())
    aggregate = aggregate_id or str(uuid4())
    identifier = event_id or str(uuid4())
    selected_type = event_type or (
        INBOUND_EVENT_TYPE if inbound else OUTBOUND_EVENT_TYPE
    )
    envelope = contract.build_envelope(
        event_id=identifier,
        event_type=selected_type,
        sequence=sequence,
        aggregate_id=aggregate,
        correlation_id=f"corr-{identifier}",
        idempotency_key=idempotency_key or f"{selected_type}:{identifier}",
        kid=kid,
        occurred_at=datetime.fromtimestamp(moment, timezone.utc).isoformat(),
        payload=payload if payload is not None else _payload(selected_type),
        source=PEER if inbound else OWNER,  # type: ignore[arg-type]
        target=OWNER if inbound else PEER,  # type: ignore[arg-type]
    )
    body = contract.canonical_bytes(envelope)
    timestamp, signed_kid, signature = signer.sign(body, now=moment)
    headers = dict(
        worker.build_headers(
            timestamp=timestamp,
            kid=signed_kid,
            signature=signature,
            event_id=envelope.event_id,
        )
    )
    return SignedMessage(envelope, body, headers)


def _resign(
    signer: security.Signer, message: SignedMessage, *, now: int
) -> SignedMessage:
    timestamp, kid, signature = signer.sign(message.body, now=now)
    headers = dict(
        worker.build_headers(
            timestamp=timestamp,
            kid=kid,
            signature=signature,
            event_id=message.envelope.event_id,
        )
    )
    return SignedMessage(message.envelope, message.body, headers)


def _signature_parts(headers: Mapping[str, str]) -> tuple[int, str, str]:
    values: dict[str, str] = {}
    for part in headers[security.SIGNATURE_HEADER].split(","):
        key, separator, value = part.strip().partition("=")
        if separator:
            values[key] = value
    return int(values["t"]), values["kid"], values["v1"]


def _enqueue(
    session: Session, signer: security.Signer, message: SignedMessage
) -> outbox.IntegrationOutbox:
    timestamp, _, signature = _signature_parts(message.headers)
    return outbox.enqueue(
        session,
        owner=OWNER,
        envelope=message.envelope,
        body=message.body,
        timestamp=timestamp,
        signature=signature,
    )


def _make_receiver(
    config: runtime_config.Phase2Config,
    verifier: security.Verifier,
    observer: observability.Phase2Observer,
    handler: financial_gates.Handler | None = None,
) -> receiver.WebhookReceiver:
    return receiver.WebhookReceiver(
        config=config, verifier=verifier, observer=observer, handler=handler
    )


def _snapshot(session: Session) -> dict[str, tuple[int, str]]:
    result: dict[str, tuple[int, str]] = {}
    for table in DOMAIN_TABLES:
        exists = session.scalar(
            text(
                "SELECT count(*) FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_name = :name"
            ),
            {"name": table},
        )
        if not exists:
            continue
        count, digest = session.execute(
            text(
                "SELECT count(*)::int, "
                "md5(coalesce(string_agg(snapshot, chr(10) ORDER BY snapshot), '')) "
                "FROM (SELECT row_to_json(t)::text AS snapshot "
                f"FROM public.{table} t) AS rows"
            )
        ).one()
        result[table] = (int(count), str(digest))
    return result


def _load_peer(module_name: str):
    path = PEER_BACKEND / "app" / "integration" / f"{module_name}.py"
    assert path.is_file(), f"peer module missing: {path}"
    spec = importlib.util.spec_from_file_location(
        f"phase2_peer_{module_name}", path
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _peer_source(module_name: str) -> str:
    filename = module_name if module_name.endswith(".py") else f"{module_name}.py"
    path = PEER_BACKEND / "app" / "integration" / filename
    assert path.is_file(), f"peer module missing: {path}"
    return path.read_text(encoding="utf-8")


def _enum_values(source: str) -> tuple[str, ...]:
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "FinancialDecision":
            values: list[str] = []
            for item in node.body:
                if (
                    isinstance(item, ast.Assign)
                    and isinstance(item.value, ast.Constant)
                    and isinstance(item.value.value, str)
                ):
                    values.append(item.value.value)
            return tuple(values)
    raise AssertionError("FinancialDecision enum not found")


class FlakyTransport:
    """Raises configured exceptions once, then delegates to the mock mailbox."""

    def __init__(
        self, delegate: outbox.Transport, failures: Mapping[str, BaseException]
    ) -> None:
        self._delegate = delegate
        self._failures = dict(failures)

    def send(
        self,
        *,
        target: str,
        event_id: str,
        body: str,
        headers: Mapping[str, str],
    ) -> outbox.DeliveryResult:
        failure = self._failures.pop(event_id, None)
        if failure is not None:
            raise failure
        return self._delegate.send(
            target=target, event_id=event_id, body=body, headers=headers
        )


# ------------------------------------------------------------- default off ---


def test_default_runtime_is_disabled_and_readiness_is_not_ready(
    db_session: Session,
    signer: security.Signer,
    verifier: security.Verifier,
    observer: observability.Phase2Observer,
) -> None:
    config = runtime_config.Phase2Config()
    assert config.enabled is False
    assert config.receiver_active is False
    assert config.worker_active is False
    assert config.financial_gate.enabled is False

    message = _signed(signer)
    result = _make_receiver(config, verifier, observer).handle(
        db_session, body=message.body, headers=message.headers
    )
    assert result.status == "disabled"
    assert result.http_status == 503
    assert observer.snapshot()["receiver.disabled"] == 1

    assert observability.health_report(config).status == "disabled"
    readiness = observability.readiness_report(
        config, keyring_available=True, transport_available=True
    )
    assert readiness.status == "not_ready"
    assert "phase2_disabled" in readiness.reasons

    with pytest.raises(runtime_config.Phase2Disabled):
        config.require_worker()


# --------------------------------------------------------------- receiver ---


def test_receiver_accepts_valid_signature_and_known_kid(
    db_session: Session,
    active_config: runtime_config.Phase2Config,
    signer: security.Signer,
    verifier: security.Verifier,
    observer: observability.Phase2Observer,
) -> None:
    message = _signed(signer)
    moment = int(datetime.now(timezone.utc).timestamp())
    result = _make_receiver(active_config, verifier, observer).handle(
        db_session,
        body=message.body,
        headers=message.headers,
        now=datetime.fromtimestamp(moment, timezone.utc),
    )
    assert result.status == "applied"
    assert result.http_status == 200
    assert result.event_id == message.envelope.event_id
    row = db_session.get(models.IntegrationInbox, result.row_id)
    assert row is not None
    assert row.status == "applied"
    assert row.kid == KID_NEW
    assert observer.snapshot()["receiver.applied"] == 1
    assert observer.snapshot()["receiver.requests"] == 1


def test_receiver_rejects_tampered_signature_unknown_kid_and_expiry(
    db_session: Session,
    active_config: runtime_config.Phase2Config,
    signer: security.Signer,
    verifier: security.Verifier,
    observer: observability.Phase2Observer,
) -> None:
    webhook = _make_receiver(active_config, verifier, observer)
    moment = int(datetime.now(timezone.utc).timestamp())
    message = _signed(signer, now=moment)
    tampered = message.body.replace(b"12.345", b"99.999")
    assert tampered != message.body
    bad = webhook.handle(
        db_session,
        body=tampered,
        headers=message.headers,
        now=datetime.fromtimestamp(moment, timezone.utc),
    )
    assert bad.status == "invalid_signature"
    assert bad.http_status == 401

    unknown_ring = key_management.ManagedKeyRing(
        [
            key_management.KeyDescriptor(
                KID_UNKNOWN, SECRET, moment - 100, None
            )
        ],
        active_kid=KID_UNKNOWN,
    )
    unknown_envelope = message.envelope.model_copy(update={"kid": KID_UNKNOWN})
    unknown_body = contract.canonical_bytes(unknown_envelope)
    timestamp, kid, signature = unknown_ring.signer().sign(
        unknown_body, now=moment
    )
    unknown_headers = dict(
        worker.build_headers(
            timestamp=timestamp,
            kid=kid,
            signature=signature,
            event_id=unknown_envelope.event_id,
        )
    )
    unknown = webhook.handle(
        db_session,
        body=unknown_body,
        headers=unknown_headers,
        now=datetime.fromtimestamp(moment, timezone.utc),
    )
    assert unknown.status == "unknown_kid"
    assert unknown.http_status == 401

    expired = _signed(signer, now=moment - 1000)
    expired_result = webhook.handle(
        db_session,
        body=expired.body,
        headers=expired.headers,
        now=datetime.fromtimestamp(moment, timezone.utc),
    )
    assert expired_result.status == "expired_timestamp"
    assert expired_result.http_status == 401
    assert inbox.metrics(db_session, owner=OWNER)["applied"] == 0


def test_receiver_validates_content_type_size_and_headers(
    db_session: Session,
    active_config: runtime_config.Phase2Config,
    signer: security.Signer,
    verifier: security.Verifier,
    observer: observability.Phase2Observer,
) -> None:
    message = _signed(signer)
    webhook = _make_receiver(active_config, verifier, observer)

    no_type = dict(message.headers)
    no_type.pop("content-type")
    assert webhook.handle(db_session, body=message.body, headers=no_type).status == (
        "unsupported_content_type"
    )

    wrong_type = dict(message.headers)
    wrong_type["content-type"] = "text/plain"
    wrong_type_result = webhook.handle(
        db_session, body=message.body, headers=wrong_type
    )
    assert wrong_type_result.http_status == 415

    wrong_event = dict(message.headers)
    wrong_event[security.EVENT_ID_HEADER] = str(uuid4())
    wrong_event_result = webhook.handle(
        db_session, body=message.body, headers=wrong_event
    )
    assert wrong_event_result.status == "event_id_header_mismatch"

    wrong_timestamp = dict(message.headers)
    wrong_timestamp[security.TIMESTAMP_HEADER] = "1"
    wrong_timestamp_result = webhook.handle(
        db_session, body=message.body, headers=wrong_timestamp
    )
    assert wrong_timestamp_result.status == "timestamp_header_mismatch"

    small_config = runtime_config.Phase2Config(
        owner=OWNER,
        enabled=True,
        receiver_enabled=True,
        max_body_bytes=len(message.body) - 1,
    )
    small = _make_receiver(small_config, verifier, observer)
    small_result = small.handle(
        db_session, body=message.body, headers=message.headers
    )
    assert small_result.status == "body_too_large"


def test_receiver_replay_is_rejected_and_idempotency_deduplicates(
    db_session: Session,
    active_config: runtime_config.Phase2Config,
    signer: security.Signer,
    verifier: security.Verifier,
    observer: observability.Phase2Observer,
) -> None:
    message = _signed(signer)
    moment = int(datetime.now(timezone.utc).timestamp())
    webhook = _make_receiver(active_config, verifier, observer)
    first = webhook.handle(db_session, body=message.body, headers=message.headers)
    replay = webhook.handle(db_session, body=message.body, headers=message.headers)
    duplicate_message = _resign(signer, message, now=moment + 1)
    duplicate = webhook.handle(
        db_session, body=duplicate_message.body, headers=duplicate_message.headers
    )
    assert first.status == "applied"
    assert replay.status == "replay"
    assert replay.http_status == 409
    assert duplicate.status == "duplicate"
    assert duplicate.row_id == first.row_id

    rows = list(
        db_session.scalars(
            select(models.IntegrationInbox).where(
                models.IntegrationInbox.owner == OWNER,
                models.IntegrationInbox.event_id == message.envelope.event_id,
            )
        )
    )
    assert len(rows) == 1
    assert rows[0].status == "applied"
    assert observer.snapshot()["receiver.replay"] == 1
    assert observer.snapshot()["receiver.duplicate"] == 1


def test_receiver_handles_duplicate_late_and_out_of_order_events(
    db_session: Session,
    active_config: runtime_config.Phase2Config,
    signer: security.Signer,
    verifier: security.Verifier,
    observer: observability.Phase2Observer,
) -> None:
    aggregate = str(uuid4())
    moment = int(datetime.now(timezone.utc).timestamp())
    webhook = _make_receiver(active_config, verifier, observer)
    first = _signed(
        signer, sequence=1, aggregate_id=aggregate, now=moment
    )
    third = _signed(
        signer, sequence=3, aggregate_id=aggregate, now=moment
    )
    second = _signed(
        signer, sequence=2, aggregate_id=aggregate, now=moment
    )
    first_result = webhook.handle(
        db_session, body=first.body, headers=first.headers
    )
    third_result = webhook.handle(
        db_session, body=third.body, headers=third.headers
    )
    assert first_result.status == "applied"
    assert third_result.status == "deferred"
    duplicate = _resign(signer, first, now=moment + 1)
    duplicate_result = webhook.handle(
        db_session, body=duplicate.body, headers=duplicate.headers
    )
    assert duplicate_result.status == "duplicate"
    second_result = webhook.handle(
        db_session, body=second.body, headers=second.headers
    )
    assert second_result.status == "applied"

    rows = list(
        db_session.scalars(
            select(models.IntegrationInbox).where(
                models.IntegrationInbox.owner == OWNER,
                models.IntegrationInbox.aggregate_id == aggregate,
            )
        )
    )
    assert {row.sequence: row.status for row in rows} == {
        1: "applied",
        2: "applied",
        3: "applied",
    }


# ----------------------------------------------------------------- worker ---


def test_worker_outbox_retry_dead_letter_and_recovery(
    db_session: Session,
    active_config: runtime_config.Phase2Config,
    signer: security.Signer,
    verifier: security.Verifier,
    mailbox: transport.Mailbox,
    observer: observability.Phase2Observer,
) -> None:
    transient = _signed(signer, inbound=False)
    permanent = _signed(signer, inbound=False)
    _enqueue(db_session, signer, transient)
    _enqueue(db_session, signer, permanent)

    def policy(
        target: str, message: transport.DeliveredMessage, attempt: int
    ) -> outbox.DeliveryResult | None:
        if message.event_id == transient.envelope.event_id and attempt == 1:
            return outbox.DeliveryResult(
                ok=False, error="transient-failure", retryable=True
            )
        if message.event_id == permanent.envelope.event_id:
            return outbox.DeliveryResult(
                ok=False, error="permanent-failure", retryable=False
            )
        return None

    mailbox.set_policy(policy)
    moment = datetime.now(timezone.utc)
    integration_worker = worker.IntegrationWorker(
        config=active_config,
        transport=transport.InMemoryTransport(mailbox, OWNER),
        verifier=verifier,
        observer=observer,
    )
    first = integration_worker.process_once(db_session, now=moment)
    assert first["outbox.delivered"] == 0
    assert first["outbox.retry"] == 1
    assert first["outbox.dead_letter"] == 1
    assert mailbox.count(PEER) == 0

    mailbox.set_policy(None)
    second = integration_worker.process_once(
        db_session, now=moment + timedelta(seconds=10)
    )
    assert second["outbox.delivered"] == 1
    assert mailbox.count(PEER) == 1
    rows = {
        row.event_id: row
        for row in db_session.scalars(
            select(models.IntegrationOutbox).where(
                models.IntegrationOutbox.owner == OWNER
            )
        )
    }
    assert rows[transient.envelope.event_id].status == "sent"
    assert rows[permanent.envelope.event_id].status == "dead_letter"
    assert observer.snapshot()["worker.cycles"] == 2


def test_worker_contains_timeout_disconnect_and_unknown_exception(
    db_session: Session,
    active_config: runtime_config.Phase2Config,
    signer: security.Signer,
    verifier: security.Verifier,
    mailbox: transport.Mailbox,
    observer: observability.Phase2Observer,
) -> None:
    timeout_message = _signed(signer, inbound=False)
    disconnect_message = _signed(signer, inbound=False)
    fatal_message = _signed(signer, inbound=False)
    for message in (timeout_message, disconnect_message, fatal_message):
        _enqueue(db_session, signer, message)

    flaky = FlakyTransport(
        transport.InMemoryTransport(mailbox, OWNER),
        {
            timeout_message.envelope.event_id: TimeoutError("timeout happened"),
            disconnect_message.envelope.event_id: ConnectionError("disconnect"),
            fatal_message.envelope.event_id: ValueError(SECRET_MARKER),
        },
    )
    integration_worker = worker.IntegrationWorker(
        config=active_config,
        transport=flaky,
        verifier=verifier,
        observer=observer,
    )
    moment = datetime.now(timezone.utc)
    first = integration_worker.process_once(db_session, now=moment)
    assert first["outbox.retry"] == 2
    assert first["outbox.dead_letter"] == 1
    assert observer.snapshot()["transport.timeout"] == 1
    assert observer.snapshot()["transport.disconnect"] == 1
    assert observer.snapshot()["transport.transport_error"] == 1
    assert SECRET_MARKER not in "\n".join(observer.render_logs())

    integration_worker._transport = transport.InMemoryTransport(  # noqa: SLF001
        mailbox, OWNER
    )
    second = integration_worker.process_once(
        db_session, now=moment + timedelta(seconds=10)
    )
    assert second["outbox.delivered"] == 2
    assert mailbox.count(PEER) == 2


def test_worker_retries_failed_inbox_and_redeferred_rows(
    db_session: Session,
    active_config: runtime_config.Phase2Config,
    signer: security.Signer,
    verifier: security.Verifier,
    mailbox: transport.Mailbox,
    observer: observability.Phase2Observer,
) -> None:
    moment = int(datetime.now(timezone.utc).timestamp())
    failed = _signed(signer, now=moment)

    def failing_handler(envelope: contract.IntegrationEnvelope) -> dict[str, Any]:
        raise RuntimeError("handler failed before any business effect")

    failure_result = inbox.receive(
        db_session,
        owner=OWNER,
        raw_body=failed.body,
        headers=failed.headers,
        verifier=verifier,
        handler=failing_handler,
        now=datetime.fromtimestamp(moment, timezone.utc),
    )
    assert failure_result.status == "failed"

    integration_worker = worker.IntegrationWorker(
        config=active_config,
        transport=transport.InMemoryTransport(mailbox, OWNER),
        verifier=verifier,
        observer=observer,
        handler=contract.record_only_handler,
    )
    retry_moment = datetime.fromtimestamp(moment + 2, timezone.utc)
    counts = integration_worker.process_once(db_session, now=retry_moment)
    assert counts["inbox_failed.retried"] == 1
    assert counts["inbox_failed.applied"] == 1
    failed_row = db_session.get(models.IntegrationInbox, failure_result.row_id)
    assert failed_row is not None
    assert failed_row.status == "applied"

    aggregate = str(uuid4())
    third = _signed(signer, sequence=3, aggregate_id=aggregate, now=moment)
    deferred_result = inbox.receive(
        db_session,
        owner=OWNER,
        raw_body=third.body,
        headers=third.headers,
        verifier=verifier,
        handler=contract.record_only_handler,
        now=datetime.fromtimestamp(moment, timezone.utc),
    )
    assert deferred_result.status == "deferred"

    later = datetime.fromtimestamp(moment + 60, timezone.utc)
    deferred_counts = integration_worker.process_once(db_session, now=later)
    assert deferred_counts["inbox_deferred.retried"] == 1
    assert deferred_counts["inbox_deferred.deferred"] == 1

    missing_one = _signed(
        signer, sequence=1, aggregate_id=aggregate, now=moment + 60
    )
    missing_two = _signed(
        signer, sequence=2, aggregate_id=aggregate, now=moment + 60
    )
    first_result = inbox.receive(
        db_session,
        owner=OWNER,
        raw_body=missing_one.body,
        headers=missing_one.headers,
        verifier=verifier,
        handler=contract.record_only_handler,
        now=later,
    )
    final_result = inbox.receive(
        db_session,
        owner=OWNER,
        raw_body=missing_two.body,
        headers=missing_two.headers,
        verifier=verifier,
        handler=contract.record_only_handler,
        now=later,
    )
    assert first_result.status == "applied"
    assert final_result.status == "applied"
    deferred_row = db_session.get(models.IntegrationInbox, deferred_result.row_id)
    assert deferred_row is not None
    assert deferred_row.status == "applied"


def test_concurrent_worker_cycles_deliver_once(
    integration_engine,
    signer: security.Signer,
    verifier: security.Verifier,
    mailbox: transport.Mailbox,
    observer: observability.Phase2Observer,
) -> None:
    message = _signed(signer, inbound=False)
    setup = integration_engine.connect()
    setup_tx = setup.begin()
    setup_session = Session(bind=setup, join_transaction_mode="create_savepoint")
    _enqueue(setup_session, signer, message)
    setup_session.commit()
    setup_tx.commit()
    setup_session.close()
    setup.close()

    barrier = threading.Barrier(2)
    errors: list[BaseException] = []
    config = runtime_config.Phase2Config(
        owner=OWNER, enabled=True, receiver_enabled=True, worker_enabled=True
    )

    def run(worker_id: str) -> None:
        try:
            connection = integration_engine.connect()
            transaction = connection.begin()
            session = Session(bind=connection, join_transaction_mode="create_savepoint")
            integration_worker = worker.IntegrationWorker(
                config=config,
                transport=transport.InMemoryTransport(mailbox, OWNER),
                verifier=verifier,
                observer=observer,
                worker_id=worker_id,
            )
            barrier.wait(timeout=20)
            integration_worker.process_once(session)
            session.commit()
            session.close()
            transaction.commit()
            connection.close()
        except BaseException as exc:  # pragma: no cover - surfaced via assert
            errors.append(exc)

    threads = [
        threading.Thread(target=run, args=(f"phase2-w-{index}",))
        for index in range(2)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert not errors, errors
    assert mailbox.count(PEER) == 1


# ----------------------------------------------------------- observability ---


def test_key_management_and_observer_do_not_leak_secrets(
    db_session: Session,
    active_config: runtime_config.Phase2Config,
    signer: security.Signer,
    verifier: security.Verifier,
    observer: observability.Phase2Observer,
) -> None:
    descriptor = key_management.KeyDescriptor(KID_NEW, SECRET, 0, None)
    managed = key_management.ManagedKeyRing([descriptor], KID_NEW)
    assert SECRET_MARKER not in repr(descriptor)
    assert SECRET_MARKER not in repr(managed)
    assert managed.kids == (KID_NEW,)

    message = _signed(
        signer,
        payload={
            INBOUND_AMOUNT_KEY: contract.jod_amount("3.210"),
            "note": SECRET_MARKER,
        },
    )
    tampered = message.body.replace(SECRET_MARKER.encode(), b"changed-note-value")
    webhook = _make_receiver(active_config, verifier, observer)
    result = webhook.handle(db_session, body=tampered, headers=message.headers)
    assert result.status == "invalid_signature"
    rendered = "\n".join(observer.render_logs())
    assert SECRET_MARKER not in rendered
    signature_value = _signature_parts(message.headers)[2]
    assert signature_value not in rendered
    for record in observer.records():
        if record.detail is not None:
            assert observability.safe_token(record.detail) == record.detail

    active = observability.health_report(active_config)
    assert active.status == "ok"
    ready = webhook_ready = observability.readiness_report(
        active_config, keyring_available=True, transport_available=True
    )
    assert ready.status == "ready"
    assert webhook_ready.status == "ready"


# -------------------------------------------------------- financial gates ---


def test_financial_gates_block_all_decisions_without_money_effects(
    db_session: Session,
    active_config: runtime_config.Phase2Config,
    signer: security.Signer,
    verifier: security.Verifier,
    observer: observability.Phase2Observer,
) -> None:
    before = _snapshot(db_session)
    assert set(financial_gates.AFFECTED_COMPONENTS) == set(
        financial_gates.FinancialDecision
    )
    for decision in financial_gates.FinancialDecision:
        context = financial_gates.DecisionContext(decision=decision)
        result = active_config.financial_gate.check(context)
        assert result.allowed is False
        assert result.reason == "phase2_financial_gate_disabled"
        with pytest.raises(financial_gates.FinancialDecisionPending):
            active_config.financial_gate.require(context)

    approved = financial_gates.FinancialGate(
        enabled=True,
        approved=[financial_gates.FinancialDecision.COD_COLLECTION_REFUND],
    )
    allowed = approved.check(
        financial_gates.DecisionContext(
            decision=financial_gates.FinancialDecision.COD_COLLECTION_REFUND
        )
    )
    assert allowed.reason == "owner_approved"
    assert financial_gates.decisions_for_event("refund.succeeded")

    gated = financial_gates.gated_handler(
        contract.record_only_handler, active_config.financial_gate
    )
    webhook = _make_receiver(active_config, verifier, observer, handler=gated)
    gated_event_type = (
        "refund.succeeded" if OWNER == "opencode" else "order.status_changed"
    )
    gated_message = _signed(
        signer,
        event_type=gated_event_type,
        payload=_payload(gated_event_type),
    )
    gated_result = webhook.handle(
        db_session, body=gated_message.body, headers=gated_message.headers
    )
    assert gated_result.status == "failed"
    assert _snapshot(db_session) == before
    assert observer.snapshot()["receiver.failed"] == 1


# ------------------------------------------------------ isolation / peers ---


def test_integration_modules_have_no_domain_or_startup_imports() -> None:
    forbidden = (
        "alembic",
        "paytabs",
        "app.main",
        "app.services.orders",
        "app.services.promotions",
        "app.services.loyalty",
        "app.services.finance",
        "app.models.orders",
    )
    for path in INTEGRATION_DIR.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not any(
                        alias.name == item or alias.name.startswith(item + ".")
                        for item in forbidden
                    ), f"forbidden import in {path.name}: {alias.name}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not any(
                    node.module == item or node.module.startswith(item + ".")
                    for item in forbidden
                ), f"forbidden import in {path.name}: {node.module}"

    versions = BACKEND_ROOT / "migrations" / "versions"
    phase2_files = [
        path.name
        for path in versions.glob("*.py")
        if "phase2" in path.name.lower() and "integration" in path.name.lower()
    ]
    assert phase2_files == []


def test_peer_phase2_modules_have_identical_defaults_and_contract_values() -> None:
    names = (
        "__init__.py",
        "financial_gates.py",
        "key_management.py",
        "observability.py",
        "receiver.py",
        "resilience.py",
        "runtime_config.py",
        "worker.py",
    )
    for name in names:
        local = (INTEGRATION_DIR / name).read_text(encoding="utf-8")
        assert _peer_source(name) == local, f"Phase 2 module drift: {name}"

    peer_runtime = _peer_source("runtime_config.py")
    peer_receiver = _peer_source("receiver.py")
    peer_worker = _peer_source("worker.py")
    assert "enabled: bool = False" in peer_runtime
    assert "receiver_enabled: bool = False" in peer_runtime
    assert "worker_enabled: bool = False" in peer_runtime
    assert "def handle(" in peer_receiver
    assert "def process_once(" in peer_worker
    assert _enum_values(_peer_source("financial_gates.py")) == _enum_values(
        (INTEGRATION_DIR / "financial_gates.py").read_text(encoding="utf-8")
    )

    peer_contract = _load_peer("contract")
    peer_security = _load_peer("security")
    assert peer_contract.LOCAL_SOURCE == PEER
    assert peer_contract.PEER_SOURCE == OWNER
    assert peer_contract.SCHEMA_VERSION == contract.SCHEMA_VERSION == 1
    assert peer_security.SIGNATURE_HEADER == security.SIGNATURE_HEADER


def test_peer_envelope_is_accepted_by_phase2_receiver(
    db_session: Session,
    active_config: runtime_config.Phase2Config,
    signer: security.Signer,
    verifier: security.Verifier,
    observer: observability.Phase2Observer,
) -> None:
    peer_contract = _load_peer("contract")
    moment = int(datetime.now(timezone.utc).timestamp())
    aggregate = str(uuid4())
    envelope = peer_contract.build_envelope(
        event_id=str(uuid4()),
        event_type=INBOUND_EVENT_TYPE,
        sequence=1,
        aggregate_id=aggregate,
        correlation_id=f"corr-{aggregate}",
        idempotency_key=f"peer:{aggregate}",
        kid=KID_NEW,
        occurred_at=datetime.fromtimestamp(moment, timezone.utc).isoformat(),
        payload={INBOUND_AMOUNT_KEY: peer_contract.jod_amount("8.765")},
        source=PEER,  # type: ignore[arg-type]
        target=OWNER,  # type: ignore[arg-type]
    )
    body = peer_contract.canonical_bytes(envelope)
    timestamp, kid, signature = signer.sign(body, now=moment)
    headers = dict(
        worker.build_headers(
            timestamp=timestamp,
            kid=kid,
            signature=signature,
            event_id=envelope.event_id,
        )
    )
    assert peer_contract.parse_envelope(body).event_id == envelope.event_id
    result = _make_receiver(active_config, verifier, observer).handle(
        db_session,
        body=body,
        headers=headers,
        now=datetime.fromtimestamp(moment, timezone.utc),
    )
    assert result.status == "applied"
    assert result.event_id == envelope.event_id


def test_worker_metrics_expose_only_sanitized_names(
    db_session: Session,
    active_config: runtime_config.Phase2Config,
    signer: security.Signer,
    verifier: security.Verifier,
    mailbox: transport.Mailbox,
    observer: observability.Phase2Observer,
) -> None:
    integration_worker = worker.IntegrationWorker(
        config=active_config,
        transport=transport.InMemoryTransport(mailbox, OWNER),
        verifier=verifier,
        observer=observer,
    )
    integration_worker.process_once(db_session)
    metrics = integration_worker.metrics(db_session)
    assert worker.sanitized_metric_names(metrics) == tuple(metrics)
    assert SECRET_MARKER not in repr(metrics)
    assert metrics["phase2.worker.cycles"] == 1
    assert metrics["outbox.sent"] == 0
    assert metrics["inbox.applied"] == 0
