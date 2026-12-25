"""Build, verify and load a de-identified historical audit copy.

The audit itself (:mod:`app.services.finance.refund_audit`) needs five related
tables. This module produces a *projection* of exactly those tables, with every
person, merchant, provider and free-text value replaced by a deterministic
pseudonym, and loads it into an isolated PostgreSQL database where the audit can
run without ever touching the source.

Design rules:

* **Read-only source.** The build session is ``SET TRANSACTION READ ONLY`` and is
  always rolled back. ``sofra_dev``, shared and production databases are refused
  before a connection is opened.
* **Deterministic pseudonyms.** A UUID becomes
  ``UUID(hmac_sha256(key, "uuid" + original)[:16])``; the same original id maps
  to the same pseudonym in every table, so foreign keys and the audit's
  ``journal.source_id == str(refund.id)`` check survive intact. Free text becomes
  ``prefix + hmac[:24]``, which preserves equality (duplicate-reference detection
  still works) without preserving the value.
* **No key in the package.** The manifest stores only a key fingerprint, so a
  package cannot be reversed by whoever holds it.
* **Refuse rather than guess.** A package with an unknown column, an extra file,
  a hash mismatch, a wrong row count or a non-synthetic phone is rejected.

Nothing here writes to the source, and nothing here is a full database copy:
excluded tables are listed in the manifest.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session

from app.services.finance.refund_audit import audit_succeeded_refunds

FORMAT = "sofra-audit-copy/1"
KEY_ENV = "SOFRA_AUDIT_PSEUDONYM_KEY"
MIN_KEY_BYTES = 32
REDACTED = "[redacted]"
PASSWORD_SENTINEL = "!de-identified-no-login"
SYNTHETIC_PHONE_PREFIX = "+9627"
SOURCE_KINDS = ("snapshot", "replica", "imported-copy")

BLOCKED_DATABASES = {
    "sofra",
    "sofra_dev",
    "sofra_prod",
    "sofra_production",
    "production",
    "prod",
    "postgres",
    "template0",
    "template1",
}
TARGET_NAME = re.compile(r"^sofra_(test|audit|copy)(_[a-z0-9]+)?$")
SAFE_CODE = re.compile(r"^[a-z0-9_.\-]{1,80}$")
SAFE_TIMEZONE = re.compile(r"^[A-Za-z][A-Za-z0-9_+\-/]{1,63}$")

EXCLUSIONS = (
    "orders: delivery_address, coupon_code, promotion_snapshot, "
    "delivery_fee_breakdown, delivery_pricing_policy_id, delivery geometry "
    "(replaced by POINT(0 0)), cancel_request_reason",
    "users: password_hash replaced by a sentinel, role_id cleared, "
    "phone_verified_at cleared",
    "finance_payment_intents: metadata_json replaced by {}",
    "finance_journal_entries: metadata_json replaced by {}, reason/memo cleared",
    "not exported: finance_webhook_events (raw signed body, signature header), "
    "finance_payment_attempts, finance_payment_status_events, finance_audit_log, "
    "finance_settlements, finance_commissions, cod, chargebacks, catalog, "
    "delivery, notifications, loyalty and chat tables",
)


class AuditCopyError(RuntimeError):
    """A guardrail refused, or the package is not usable."""


# ---------------------------------------------------------------------------
# Package layout
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TableSpec:
    name: str
    columns: tuple[str, ...]


# Insert order is also foreign-key order.
TABLES: tuple[TableSpec, ...] = (
    TableSpec("brands", ("id", "name", "review_status", "is_active", "is_test_data")),
    TableSpec("stores", ("id", "name", "is_active")),
    TableSpec(
        "branches",
        (
            "id",
            "brand_id",
            "store_id",
            "name",
            "timezone_name",
            "is_test_data",
            "data_verification_status",
            "test_service_status",
            "review_status",
            "delivery_enabled",
        ),
    ),
    TableSpec(
        "users",
        ("id", "phone_e164", "password_hash", "role_id", "status"),
    ),
    TableSpec(
        "orders",
        (
            "id",
            "customer_id",
            "branch_id",
            "store_id",
            "status",
            "payment_status",
            "currency",
            "subtotal",
            "delivery_fee",
            "total",
            "promotion_discount",
            "delivery_discount",
            "loyalty_discount",
            "discount_total",
            "loyalty_points_redeemed",
            "is_test_order",
            "idempotency_key",
            "request_hash",
            "delivery_address",
            "latitude",
            "longitude",
            "delivery_fee_source",
            "created_at",
            "updated_at",
        ),
    ),
    TableSpec(
        "finance_payment_intents",
        (
            "id",
            "order_id",
            "customer_id",
            "store_id",
            "amount",
            "currency",
            "method",
            "status",
            "provider_code",
            "provider_reference",
            "idempotency_key",
            "expires_at",
            "created_at",
            "updated_at",
        ),
    ),
    TableSpec(
        "finance_journal_entries",
        (
            "id",
            "sequence",
            "reference",
            "currency",
            "idempotency_key",
            "fingerprint",
            "occurred_at",
            "recorded_at",
            "actor",
            "source_type",
            "source_id",
            "reason",
            "reversal_of",
        ),
    ),
    TableSpec(
        "finance_journal_lines",
        (
            "id",
            "transaction_id",
            "line_number",
            "account_code",
            "side",
            "amount",
            "memo",
        ),
    ),
    TableSpec(
        "finance_refunds",
        (
            "id",
            "payment_intent_id",
            "order_id",
            "amount",
            "currency",
            "status",
            "reason",
            "commission_policy",
            "requested_by",
            "approved_by",
            "approved_at",
            "provider_reference",
            "failure_code",
            "idempotency_key",
            "journal_entry_id",
            "created_at",
            "updated_at",
        ),
    ),
)

TABLE_BY_NAME = {spec.name: spec for spec in TABLES}
REQUIRED_TABLES: tuple[str, ...] = tuple(spec.name for spec in TABLES)
UUID_COLUMNS = {
    "brands": ("id",),
    "stores": ("id",),
    "branches": ("id", "brand_id", "store_id"),
    "users": ("id",),
    "orders": ("id", "customer_id", "branch_id", "store_id"),
    "finance_payment_intents": (
        "id",
        "order_id",
        "customer_id",
        "store_id",
    ),
    "finance_journal_entries": ("id", "reversal_of"),
    "finance_journal_lines": ("id", "transaction_id"),
    "finance_refunds": (
        "id",
        "payment_intent_id",
        "order_id",
        "journal_entry_id",
    ),
}


def load_key(key_file: str | None = None) -> bytes:
    """Read the pseudonym key from a file or the environment. Never log it."""
    raw = None
    if key_file:
        path = Path(key_file)
        if not path.is_file():
            raise AuditCopyError("the pseudonym key file does not exist")
        raw = path.read_bytes().strip()
    else:
        value = os.getenv(KEY_ENV)
        raw = value.encode("utf-8") if value else None
    if raw is None or len(raw) < MIN_KEY_BYTES:
        raise AuditCopyError(
            f"a pseudonym key of at least {MIN_KEY_BYTES} bytes is required "
            f"(--pseudonym-key-file or {KEY_ENV}); no weak default is used"
        )
    return raw


class Pseudonymizer:
    """Deterministic, keyed replacement of ids and free text."""

    def __init__(self, key: bytes) -> None:
        if len(key) < MIN_KEY_BYTES:
            raise AuditCopyError("pseudonym key is too short")
        self._key = key
        self.key_id = hashlib.sha256(key).hexdigest()[:12]

    def _mac(self, namespace: str, value: str) -> bytes:
        return hmac.new(
            self._key,
            namespace.encode() + b"\x00" + value.strip().lower().encode(),
            hashlib.sha256,
        ).digest()

    def uuid_for(self, value: Any) -> str:
        digest = self._mac("uuid", str(value))
        return str(uuid.UUID(bytes=digest[:16], version=5))

    def token(self, prefix: str, value: Any) -> str:
        return prefix + self._mac("text", str(value)).hex()[:24]

    def phone(self, value: Any) -> str:
        digits = int.from_bytes(self._mac("phone", str(value))[:4], "big") % 10**8
        return f"{SYNTHETIC_PHONE_PREFIX}{digits:08d}"

    def operator(self, value: Any) -> str:
        return self.token("operator_", value)

    def hash64(self, value: Any) -> str:
        return self._mac("hash", str(value)).hex()


def _amount(value: Any) -> str:
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise AuditCopyError("a money column is not a decimal") from exc
    return f"{number:f}"


def _stamp(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        moment = value
    else:
        try:
            moment = datetime.fromisoformat(str(value))
        except ValueError as exc:
            raise AuditCopyError("a timestamp column is not ISO-8601") from exc
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).isoformat()


def _safe_code(value: Any) -> str | None:
    if value is None:
        return None
    text_value = str(value).strip()
    return text_value if SAFE_CODE.match(text_value) else REDACTED


def _rewrite_source_id(row: dict[str, Any], p: Pseudonymizer) -> str | None:
    raw = row.get("source_id")
    if raw is None:
        return None
    try:
        uuid.UUID(str(raw))
    except ValueError:
        return p.token("src_", raw)
    return p.uuid_for(raw)


def _rewrite_idempotency(key: Any, p: Pseudonymizer) -> str:
    text_value = str(key)
    prefix = "refund.settle:"
    if text_value.startswith(prefix):
        suffix = text_value[len(prefix) :]
        try:
            uuid.UUID(suffix)
        except ValueError:
            return p.token("idem_", text_value)
        return prefix + p.uuid_for(suffix)
    return p.token("idem_", text_value)


# ---------------------------------------------------------------------------
# Transform one row per table
# ---------------------------------------------------------------------------


def _transform(table: str, row: dict[str, Any], p: Pseudonymizer) -> dict[str, Any]:
    if table == "brands":
        return {
            "id": p.uuid_for(row["id"]),
            "name": p.token("brand_", row["name"]),
            "review_status": "draft",
            "is_active": True,
            "is_test_data": True,
        }
    if table == "stores":
        return {
            "id": p.uuid_for(row["id"]),
            "name": p.token("store_", row["name"]),
            "is_active": True,
        }
    if table == "branches":
        timezone_name = str(row.get("timezone_name") or "UTC")
        return {
            "id": p.uuid_for(row["id"]),
            "brand_id": p.uuid_for(row["brand_id"]),
            "store_id": p.uuid_for(row["store_id"]),
            "name": p.token("branch_", row["name"]),
            "timezone_name": (
                timezone_name if SAFE_TIMEZONE.match(timezone_name) else "UTC"
            ),
            "is_test_data": True,
            "data_verification_status": "test_fixture",
            "test_service_status": "unknown",
            "review_status": "draft",
            "delivery_enabled": True,
        }
    if table == "users":
        return {
            "id": p.uuid_for(row["id"]),
            "phone_e164": p.phone(row["id"]),
            "password_hash": PASSWORD_SENTINEL,
            "role_id": None,
            "status": "disabled",
        }
    if table == "orders":
        return {
            "id": p.uuid_for(row["id"]),
            "customer_id": p.uuid_for(row["customer_id"]),
            "branch_id": p.uuid_for(row["branch_id"]),
            "store_id": p.uuid_for(row["store_id"]),
            "status": row["status"],
            "payment_status": row["payment_status"],
            "currency": row["currency"],
            "subtotal": _amount(row["subtotal"]),
            "delivery_fee": _amount(row["delivery_fee"]),
            "total": _amount(row["total"]),
            "promotion_discount": _amount(row["promotion_discount"]),
            "delivery_discount": _amount(row["delivery_discount"]),
            "loyalty_discount": _amount(row["loyalty_discount"]),
            "discount_total": _amount(row["discount_total"]),
            "loyalty_points_redeemed": int(row["loyalty_points_redeemed"]),
            "is_test_order": True,
            "idempotency_key": p.token("idem_", row["idempotency_key"]),
            "request_hash": p.hash64(row["request_hash"]),
            "delivery_address": REDACTED,
            "latitude": "0",
            "longitude": "0",
            "delivery_fee_source": "redacted",
            "created_at": _stamp(row["created_at"]),
            "updated_at": _stamp(row["updated_at"]),
        }
    if table == "finance_payment_intents":
        reference = row.get("provider_reference")
        return {
            "id": p.uuid_for(row["id"]),
            "order_id": p.uuid_for(row["order_id"]),
            "customer_id": p.uuid_for(row["customer_id"]),
            "store_id": (
                p.uuid_for(row["store_id"]) if row.get("store_id") else None
            ),
            "amount": _amount(row["amount"]),
            "currency": row["currency"],
            "method": row["method"],
            "status": row["status"],
            "provider_code": _safe_code(row.get("provider_code")),
            "provider_reference": (
                p.token("ref_", reference) if reference else None
            ),
            "idempotency_key": p.token("idem_", row["idempotency_key"]),
            "expires_at": _stamp(row["expires_at"]),
            "created_at": _stamp(row["created_at"]),
            "updated_at": _stamp(row["updated_at"]),
        }
    if table == "finance_journal_entries":
        return {
            "id": p.uuid_for(row["id"]),
            "sequence": int(row["sequence"]),
            "reference": p.token("jref_", row["reference"]),
            "currency": row["currency"],
            "idempotency_key": _rewrite_idempotency(row["idempotency_key"], p),
            "fingerprint": p.hash64(row["fingerprint"]),
            "occurred_at": _stamp(row["occurred_at"]),
            "recorded_at": _stamp(row["recorded_at"]),
            "actor": p.operator(row["actor"]),
            "source_type": row["source_type"],
            "source_id": _rewrite_source_id(row, p),
            "reason": None,
            "reversal_of": (
                p.uuid_for(row["reversal_of"]) if row.get("reversal_of") else None
            ),
        }
    if table == "finance_journal_lines":
        return {
            "id": p.uuid_for(row["id"]),
            "transaction_id": p.uuid_for(row["transaction_id"]),
            "line_number": int(row["line_number"]),
            "account_code": row["account_code"],
            "side": row["side"],
            "amount": _amount(row["amount"]),
            "memo": None,
        }
    if table == "finance_refunds":
        reference = row.get("provider_reference")
        return {
            "id": p.uuid_for(row["id"]),
            "payment_intent_id": p.uuid_for(row["payment_intent_id"]),
            "order_id": p.uuid_for(row["order_id"]),
            "amount": _amount(row["amount"]),
            "currency": row["currency"],
            "status": row["status"],
            "reason": REDACTED,
            "commission_policy": row["commission_policy"],
            "requested_by": p.operator(row["requested_by"]),
            "approved_by": (
                p.operator(row["approved_by"]) if row.get("approved_by") else None
            ),
            "approved_at": _stamp(row.get("approved_at")),
            "provider_reference": (
                p.token("ref_", reference) if reference else None
            ),
            "failure_code": _safe_code(row.get("failure_code")),
            "idempotency_key": p.token("idem_", row["idempotency_key"]),
            "journal_entry_id": (
                p.uuid_for(row["journal_entry_id"])
                if row.get("journal_entry_id")
                else None
            ),
            "created_at": _stamp(row["created_at"]),
            "updated_at": _stamp(row["updated_at"]),
        }
    raise AuditCopyError(f"unknown table {table!r}")


# ---------------------------------------------------------------------------
# Guards
# ---------------------------------------------------------------------------


def _database_name(url_text: str, label: str) -> str:
    try:
        url = make_url(url_text)
    except Exception as exc:
        raise AuditCopyError(f"{label} is not a valid database URL") from exc
    name = (url.database or "").strip()
    if not name:
        raise AuditCopyError(f"{label} names no database")
    return name


def _refuse_shared(name: str, label: str) -> None:
    lowered = name.lower()
    if lowered in BLOCKED_DATABASES or "prod" in lowered or "dev" in lowered:
        raise AuditCopyError(
            f"{label} '{name}' is a shared, dev or production database"
        )


def guard_source(
    url_text: str, confirmed: str, source_kind: str, authorization: str
) -> str:
    name = _database_name(url_text, "--source-url")
    _refuse_shared(name, "source database")
    if name != confirmed:
        raise AuditCopyError("--confirm-source-database must match the source name")
    if source_kind not in SOURCE_KINDS:
        raise AuditCopyError(
            f"--source-kind must be one of {', '.join(SOURCE_KINDS)}; "
            "a primary/production database is never a valid source"
        )
    if not authorization.strip():
        raise AuditCopyError("--authorization-reference is required")
    return name


def guard_target(url_text: str, confirmed: str) -> str:
    name = _database_name(url_text, "--target-url")
    if not TARGET_NAME.match(name):
        raise AuditCopyError(
            "the target must be an isolated audit database named sofra_test, "
            "sofra_audit, sofra_copy or sofra_<one of those>_<suffix>"
        )
    if name != confirmed:
        raise AuditCopyError("--confirm-target-database must match the target name")
    return name


# ---------------------------------------------------------------------------
# Extraction
# ---------------------------------------------------------------------------

_REFUND_SQL = """
SELECT id, payment_intent_id, order_id, amount, currency, status, reason,
       commission_policy, requested_by, approved_by, approved_at,
       provider_reference, failure_code, idempotency_key, journal_entry_id,
       created_at, updated_at
FROM finance_refunds
WHERE status = 'succeeded'
  {cutoff}
ORDER BY created_at, id
{limit}
"""

_INTENT_SQL = """
SELECT id, order_id, customer_id, store_id, amount, currency, method, status,
       provider_code, provider_reference, idempotency_key, expires_at,
       created_at, updated_at
FROM finance_payment_intents
WHERE id = ANY(CAST(:ids AS uuid[]))
ORDER BY id
"""

_ORDER_SQL = """
SELECT id, customer_id, branch_id, store_id, status, payment_status, currency,
       subtotal, delivery_fee, total, promotion_discount, delivery_discount,
       loyalty_discount, discount_total, loyalty_points_redeemed,
       is_test_order, idempotency_key, request_hash, created_at, updated_at
FROM orders
WHERE id = ANY(CAST(:ids AS uuid[]))
ORDER BY id
"""

_USER_SQL = "SELECT id FROM users WHERE id = ANY(CAST(:ids AS uuid[])) ORDER BY id"

_BRANCH_SQL = """
SELECT id, brand_id, store_id, name, timezone_name
FROM branches
WHERE id = ANY(CAST(:ids AS uuid[]))
ORDER BY id
"""

_STORE_SQL = (
    "SELECT id, name FROM stores WHERE id = ANY(CAST(:ids AS uuid[])) ORDER BY id"
)

_BRAND_SQL = (
    "SELECT id, name FROM brands WHERE id = ANY(CAST(:ids AS uuid[])) ORDER BY id"
)

_JOURNAL_SQL = """
SELECT id, sequence, reference, currency, idempotency_key, fingerprint,
       occurred_at, recorded_at, actor, source_type, source_id, reason,
       reversal_of
FROM finance_journal_entries
WHERE (source_type = 'refund' AND source_id = ANY(:refund_ids))
   OR idempotency_key = ANY(:commit_keys)
   OR id = ANY(CAST(:journal_ids AS uuid[]))
ORDER BY sequence, id
"""

_LINE_SQL = """
SELECT id, transaction_id, line_number, account_code, side, amount, memo
FROM finance_journal_lines
WHERE transaction_id = ANY(CAST(:ids AS uuid[]))
ORDER BY transaction_id, line_number
"""


def _rows(conn: Any, sql: str, params: dict[str, Any] | None = None) -> list[dict]:
    result = conn.execute(text(sql), params or {})
    return [dict(row) for row in result.mappings()]


def _extract(
    conn: Any, *, created_before: datetime | None, limit: int | None
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    cutoff = ""
    params: dict[str, Any] = {}
    if created_before is not None:
        cutoff = "AND created_at < :cutoff"
        params["cutoff"] = created_before
    limit_sql = ""
    if limit is not None:
        limit_sql = "LIMIT :limit"
        params["limit"] = limit
    refunds = _rows(conn, _REFUND_SQL.format(cutoff=cutoff, limit=limit_sql), params)
    if not refunds:
        raise AuditCopyError("the source has no succeeded refund in the scope")

    refund_ids = [str(row["id"]) for row in refunds]
    intent_ids = sorted({str(row["payment_intent_id"]) for row in refunds})
    order_ids = sorted({str(row["order_id"]) for row in refunds})
    journal_ids = sorted(
        {str(row["journal_entry_id"]) for row in refunds if row["journal_entry_id"]}
    )

    intents = _rows(conn, _INTENT_SQL, {"ids": intent_ids})
    orders = _rows(conn, _ORDER_SQL, {"ids": order_ids})
    customer_ids = sorted({str(row["customer_id"]) for row in intents})
    users = _rows(conn, _USER_SQL, {"ids": customer_ids})
    branch_ids = sorted({str(row["branch_id"]) for row in orders})
    branches = _rows(conn, _BRANCH_SQL, {"ids": branch_ids})
    store_ids = sorted(
        {str(row["store_id"]) for row in orders}
        | {str(row["store_id"]) for row in branches}
    )
    stores = _rows(conn, _STORE_SQL, {"ids": store_ids})
    brand_ids = sorted({str(row["brand_id"]) for row in branches})
    brands = _rows(conn, _BRAND_SQL, {"ids": brand_ids})

    journals = _rows(
        conn,
        _JOURNAL_SQL,
        {
            "refund_ids": refund_ids,
            "commit_keys": [f"refund.settle:{item}" for item in refund_ids],
            "journal_ids": journal_ids,
        },
    )
    entries: list[dict[str, Any]] = journals
    journal_row_ids = [str(row["id"]) for row in journals]
    lines = (
        _rows(conn, _LINE_SQL, {"ids": journal_row_ids}) if journal_row_ids else []
    )

    scope = {
        "refund_statuses": ["succeeded"],
        "created_before": _stamp(created_before),
        "limit": limit,
        "refunds": len(refunds),
        "intents": len(intents),
        "orders": len(orders),
        "journals": len(entries),
        "lines": len(lines),
    }
    return (
        {
            "brands": brands,
            "stores": stores,
            "branches": branches,
            "users": users,
            "orders": orders,
            "finance_payment_intents": intents,
            "finance_journal_entries": entries,
            "finance_journal_lines": lines,
            "finance_refunds": refunds,
        },
        scope,
    )


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------


def _audit_schema() -> str:
    schema = os.getenv("SOFRA_DB_SCHEMA", "sofra_core").strip() or "sofra_core"
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", schema):
        raise AuditCopyError("invalid SOFRA_DB_SCHEMA")
    return schema


def build_package(
    *,
    source_url: str,
    confirm_source: str,
    source_kind: str,
    authorization_reference: str,
    output_dir: str | Path,
    key: bytes,
    created_before: datetime | None = None,
    limit: int | None = None,
) -> dict[str, Any]:
    """Read the source read-only and write a de-identified package."""
    guard_source(source_url, confirm_source, source_kind, authorization_reference)
    if limit is not None and limit < 1:
        raise AuditCopyError("--limit must be at least 1")
    out = Path(output_dir)
    if out.exists() and any(out.iterdir()):
        raise AuditCopyError("the output directory is not empty")

    pseudonym = Pseudonymizer(key)
    schema = _audit_schema()
    engine = create_engine(source_url, pool_pre_ping=True)
    try:
        with engine.connect() as conn:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            conn.execute(text(f'SET search_path TO "{schema}", public'))
            raw, scope = _extract(conn, created_before=created_before, limit=limit)
            revisions = [
                str(item)
                for item in conn.execute(
                    text(f'SELECT version_num FROM "{schema}".alembic_version')
                ).scalars()
            ]
            conn.rollback()
    finally:
        engine.dispose()

    if len(revisions) != 1:
        raise AuditCopyError(
            "the source alembic_version does not hold exactly one head; "
            "an ambiguous schema is not a valid audit source"
        )
    revision = revisions[0]

    out.mkdir(parents=True, exist_ok=True)
    tables: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    for spec in TABLES:
        payload = [
            _transform(spec.name, row, pseudonym) for row in raw.get(spec.name, [])
        ]
        payload.sort(key=lambda item: item[spec.columns[0]])
        body = "".join(
            json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n"
            for row in payload
        ).encode("utf-8")
        path = out / f"{spec.name}.jsonl"
        path.write_bytes(body)
        counts[spec.name] = len(payload)
        tables.append(
            {
                "name": spec.name,
                "file": path.name,
                "rows": len(payload),
                "sha256": hashlib.sha256(body).hexdigest(),
                "columns": list(spec.columns),
            }
        )

    manifest = {
        "format": FORMAT,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source": {
            "kind": source_kind,
            "authorization_reference": authorization_reference,
            "schema_revision": revision,
            "database_class": (
                "isolated" if "test" in confirm_source.lower() else "copy"
            ),
        },
        "scope": scope,
        "pseudonymization": {
            "algorithm": "hmac-sha256",
            "key_id": pseudonym.key_id,
            "id_strategy": "uuid-from-hmac[:16]",
            "text_strategy": "prefix+hmac[:24]",
            "phone_strategy": "synthetic +9627 prefix",
        },
        "redactions": [
            "names (users, stores, branches, brands) -> keyed tokens",
            "phone numbers -> synthetic +9627 numbers",
            "password hashes -> sentinel",
            "provider references -> equality-preserving tokens",
            "free text (reason, memo, metadata) -> redacted or {}",
            "order delivery address/location -> [redacted] / POINT(0 0)",
        ],
        "exclusions": list(EXCLUSIONS),
        "tables": tables,
    }
    (out / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return manifest


# ---------------------------------------------------------------------------
# Package verification (no database)
# ---------------------------------------------------------------------------


def _iter_strings(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _iter_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _iter_strings(item)


_FORBIDDEN_VALUE = re.compile(r"@|https?://|Bearer\s|sk_live|-----BEGIN")
_PHONE_SHAPE = re.compile(r"^\+?[1-9][0-9]{8,15}$")


def read_package(package_dir: str | Path) -> tuple[dict[str, Any], dict[str, list]]:
    """Verify hashes, file set, row counts and columns, then return the rows."""
    root = Path(package_dir)
    manifest_path = root / "manifest.json"
    if not manifest_path.is_file():
        raise AuditCopyError("manifest.json is missing")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("format") != FORMAT:
        raise AuditCopyError("unknown package format")
    entries = manifest.get("tables") or []
    names = [entry["name"] for entry in entries]
    if sorted(names) != sorted(TABLE_BY_NAME):
        raise AuditCopyError("the manifest does not describe the expected tables")
    expected_files = {"manifest.json"} | {entry["file"] for entry in entries}
    actual_files = {path.name for path in root.iterdir() if path.is_file()}
    if actual_files != expected_files:
        raise AuditCopyError("the package contains unexpected or missing files")

    rows: dict[str, list] = {}
    for entry in entries:
        spec = TABLE_BY_NAME[entry["name"]]
        if tuple(entry["columns"]) != spec.columns:
            raise AuditCopyError(f"{spec.name}: column list differs from the spec")
        body = (root / entry["file"]).read_bytes()
        if hashlib.sha256(body).hexdigest() != entry["sha256"]:
            raise AuditCopyError(f"{spec.name}: sha256 mismatch")
        payload = [
            json.loads(line)
            for line in body.decode("utf-8").splitlines()
            if line.strip()
        ]
        if len(payload) != entry["rows"]:
            raise AuditCopyError(f"{spec.name}: row count differs from the manifest")
        rows[spec.name] = payload
    return manifest, rows


def verify_package(package_dir: str | Path) -> dict[str, Any]:
    """Structural and privacy checks. Returns counts and non-zero issues."""
    manifest, rows = read_package(package_dir)
    issues: dict[str, int] = {}

    def bump(code: str) -> None:
        issues[code] = issues.get(code, 0) + 1

    for spec in TABLES:
        for row in rows[spec.name]:
            if set(row) != set(spec.columns):
                bump("unknown_or_missing_column")
            for key in UUID_COLUMNS[spec.name]:
                value = row.get(key)
                if value is None:
                    continue
                try:
                    uuid.UUID(str(value))
                except ValueError:
                    bump("invalid_uuid")
            for value in _iter_strings(row):
                if _FORBIDDEN_VALUE.search(value):
                    bump("forbidden_value")
                if _PHONE_SHAPE.match(value) and not value.startswith(
                    SYNTHETIC_PHONE_PREFIX
                ):
                    bump("non_synthetic_phone")
            if spec.name == "orders" and row.get("delivery_address") != REDACTED:
                bump("order_address_not_redacted")
            if spec.name == "users" and row.get("password_hash") != PASSWORD_SENTINEL:
                bump("password_hash_not_redacted")
            if spec.name == "finance_refunds" and row.get("reason") != REDACTED:
                bump("refund_reason_not_redacted")
    return {
        "issues": issues,
        "counts": {spec.name: len(rows[spec.name]) for spec in TABLES},
        "key_id": manifest["pseudonymization"]["key_id"],
        "schema_revision": manifest["source"]["schema_revision"],
    }


# ---------------------------------------------------------------------------
# Schema parity
# ---------------------------------------------------------------------------


def verify_schema_parity(*, package_dir: str | Path, target_url: str) -> dict[str, Any]:
    """Prove the target is the same migrated head as the package source.

    A matching ``alembic_version`` row is necessary but not sufficient: a hand
    built database can carry the right marker with the wrong tables. This check
    therefore requires one single revision string, equality with the revision
    recorded at export time, and every column the package writes in each of the
    required tables.
    """
    manifest, _rows = read_package(package_dir)
    expected = manifest["source"]["schema_revision"]
    revisions: list[str] = []
    issues: dict[str, int] = {}
    schema = _audit_schema()
    engine = create_engine(target_url, pool_pre_ping=True)
    try:
        with engine.connect() as conn:
            revisions = [
                str(item)
                for item in conn.execute(
                    text(f'SELECT version_num FROM "{schema}".alembic_version')
                ).scalars()
            ]
            if len(revisions) != 1:
                issues["target_head_not_single"] = max(len(revisions), 1)
            elif revisions[0] != expected:
                issues["target_head_mismatch"] = 1
            for spec in TABLES:
                exists = conn.scalar(
                    text("SELECT to_regclass(:qualified)"),
                    {"qualified": f"{schema}.{spec.name}"},
                )
                if exists is None:
                    issues[f"table_missing:{spec.name}"] = 1
                    continue
                columns = {
                    str(name)
                    for name in conn.execute(
                        text(
                            "SELECT column_name FROM information_schema.columns "
                            "WHERE table_schema = :schema AND table_name = :name"
                        ),
                        {"name": spec.name, "schema": schema},
                    ).scalars()
                }
                missing = set(spec.columns) - columns
                if missing:
                    issues[f"column_missing:{spec.name}"] = len(missing)
    finally:
        engine.dispose()
    return {
        "expected_head": expected,
        "target_head": revisions[0] if len(revisions) == 1 else None,
        "target_revisions": revisions,
        "required_tables": list(REQUIRED_TABLES),
        "issues": issues,
        "clean": not issues,
    }


# ---------------------------------------------------------------------------
# Load
# ---------------------------------------------------------------------------

_INSERT_SQL = {
    "orders": (
        "INSERT INTO orders (id, customer_id, branch_id, store_id, status, "
        "payment_status, currency, subtotal, delivery_fee, total, "
        "promotion_discount, delivery_discount, loyalty_discount, "
        "discount_total, loyalty_points_redeemed, is_test_order, "
        "idempotency_key, request_hash, delivery_address, latitude, longitude, "
        "delivery_location, delivery_fee_source, created_at, updated_at) "
        "VALUES (:id, :customer_id, :branch_id, :store_id, :status, "
        ":payment_status, :currency, :subtotal, :delivery_fee, :total, "
        ":promotion_discount, :delivery_discount, :loyalty_discount, "
        ":discount_total, :loyalty_points_redeemed, :is_test_order, "
        ":idempotency_key, :request_hash, :delivery_address, :latitude, "
        ":longitude, ST_SetSRID(ST_MakePoint(0, 0), 4326), "
        ":delivery_fee_source, :created_at, :updated_at)"
    ),
    "finance_payment_intents": (
        "INSERT INTO finance_payment_intents (id, order_id, customer_id, "
        "store_id, amount, currency, method, status, provider_code, "
        "provider_reference, idempotency_key, metadata_json, expires_at, "
        "created_at, updated_at) VALUES (:id, :order_id, :customer_id, "
        ":store_id, :amount, :currency, :method, :status, :provider_code, "
        ":provider_reference, :idempotency_key, '{}'::jsonb, :expires_at, "
        ":created_at, :updated_at)"
    ),
    "finance_journal_entries": (
        "INSERT INTO finance_journal_entries (id, sequence, reference, "
        "currency, idempotency_key, fingerprint, occurred_at, recorded_at, "
        "actor, source_type, source_id, reason, reversal_of, metadata_json) "
        "VALUES (:id, :sequence, :reference, :currency, :idempotency_key, "
        ":fingerprint, :occurred_at, :recorded_at, :actor, :source_type, "
        ":source_id, :reason, NULL, '{}'::jsonb)"
    ),
}

_DEFAULT_INSERT = {
    spec.name: (
        f"INSERT INTO {spec.name} ({', '.join(spec.columns)}) VALUES "
        f"({', '.join(':' + column for column in spec.columns)})"
    )
    for spec in TABLES
}


def _insert_sql(spec: TableSpec) -> str:
    return _INSERT_SQL.get(spec.name) or _DEFAULT_INSERT[spec.name]


def load_package(
    *, package_dir: str | Path, target_url: str, confirm_target: str
) -> dict[str, Any]:
    """Load a verified package into an empty, migrated, isolated database."""
    name = guard_target(target_url, confirm_target)
    parity = verify_schema_parity(package_dir=package_dir, target_url=target_url)
    if not parity["clean"]:
        raise AuditCopyError(
            "the target schema is not the same migrated head as the source: "
            + ", ".join(sorted(parity["issues"]))
        )
    manifest, rows = read_package(package_dir)
    schema = _audit_schema()
    engine = create_engine(target_url, pool_pre_ping=True)
    try:
        with engine.begin() as conn:
            conn.execute(text(f'SET search_path TO "{schema}", public'))
            existing_refunds = conn.scalar(
                text("SELECT count(*) FROM finance_refunds")
            )
            existing_orders = conn.scalar(text("SELECT count(*) FROM orders"))
            if existing_refunds or existing_orders:
                raise AuditCopyError(
                    "the target is not empty; use a fresh audit database"
                )
            for spec in TABLES:
                payload = rows[spec.name]
                if not payload:
                    continue
                conn.execute(text(_insert_sql(spec)), payload)
            # reversal_of is a self-reference; resolve it after the rows exist.
            reversals = [
                (row["id"], row["reversal_of"])
                for row in rows["finance_journal_entries"]
                if row.get("reversal_of")
            ]
            for row_id, target in reversals:
                conn.execute(
                    text(
                        "UPDATE finance_journal_entries SET reversal_of = :target "
                        "WHERE id = :id"
                    ),
                    {"id": row_id, "target": target},
                )
    finally:
        engine.dispose()
    return {
        "target_database": name,
        "loaded": {spec.name: len(rows[spec.name]) for spec in TABLES},
    }


# ---------------------------------------------------------------------------
# Post-import verification
# ---------------------------------------------------------------------------

_ORPHANS = {
    "orphan_refund_intent": (
        "SELECT count(*) FROM finance_refunds r LEFT JOIN finance_payment_intents i "
        "ON i.id = r.payment_intent_id WHERE i.id IS NULL"
    ),
    "orphan_refund_order": (
        "SELECT count(*) FROM finance_refunds r LEFT JOIN orders o "
        "ON o.id = r.order_id WHERE o.id IS NULL"
    ),
    "orphan_intent_order": (
        "SELECT count(*) FROM finance_payment_intents i LEFT JOIN orders o "
        "ON o.id = i.order_id WHERE o.id IS NULL"
    ),
    "orphan_intent_customer": (
        "SELECT count(*) FROM finance_payment_intents i LEFT JOIN users u "
        "ON u.id = i.customer_id WHERE u.id IS NULL"
    ),
    "orphan_order_branch": (
        "SELECT count(*) FROM orders o LEFT JOIN branches b "
        "ON b.id = o.branch_id WHERE b.id IS NULL"
    ),
    "orphan_order_store": (
        "SELECT count(*) FROM orders o LEFT JOIN stores s "
        "ON s.id = o.store_id WHERE s.id IS NULL"
    ),
    "orphan_branch_store": (
        "SELECT count(*) FROM branches b LEFT JOIN stores s "
        "ON s.id = b.store_id WHERE s.id IS NULL"
    ),
    "orphan_branch_brand": (
        "SELECT count(*) FROM branches b LEFT JOIN brands g "
        "ON g.id = b.brand_id WHERE g.id IS NULL"
    ),
    "orphan_line_journal": (
        "SELECT count(*) FROM finance_journal_lines l "
        "LEFT JOIN finance_journal_entries e ON e.id = l.transaction_id "
        "WHERE e.id IS NULL"
    ),
}

_OTHER_CHECKS = {
    "journal_unbalanced": (
        "SELECT count(*) FROM (SELECT e.id FROM finance_journal_entries e "
        "LEFT JOIN finance_journal_lines l ON l.transaction_id = e.id "
        "GROUP BY e.id HAVING count(l.id) = 0 OR "
        "coalesce(sum(CASE WHEN l.side = 'debit' THEN l.amount ELSE 0 END), 0) "
        "<> coalesce(sum(CASE WHEN l.side = 'credit' THEN l.amount ELSE 0 END), 0)"
        ") t"
    ),
    "journal_source_mismatch": (
        "SELECT count(*) FROM finance_refunds r "
        "JOIN finance_journal_entries e ON e.id = r.journal_entry_id "
        "WHERE e.source_type <> 'refund' OR e.source_id <> r.id::text"
    ),
    "refund_journal_missing": (
        "SELECT count(*) FROM finance_refunds WHERE journal_entry_id IS NULL"
    ),
    "duplicate_refund_reference": (
        "SELECT count(*) FROM (SELECT provider_reference "
        "FROM finance_refunds WHERE provider_reference IS NOT NULL "
        "GROUP BY provider_reference HAVING count(*) > 1) t"
    ),
    "nonpositive_refund_amount": (
        "SELECT count(*) FROM finance_refunds WHERE amount <= 0"
    ),
    "amount_precision": (
        "SELECT count(*) FROM finance_refunds WHERE scale(amount) > 3"
    ),
    "currency_mismatch": (
        "SELECT count(*) FROM finance_refunds r "
        "JOIN finance_payment_intents i ON i.id = r.payment_intent_id "
        "WHERE upper(r.currency) <> upper(i.currency)"
    ),
    "refund_exceeds_payment": (
        "SELECT count(*) FROM (SELECT r.payment_intent_id, "
        "sum(r.amount) AS refunded, max(i.amount) AS captured "
        "FROM finance_refunds r JOIN finance_payment_intents i "
        "ON i.id = r.payment_intent_id GROUP BY r.payment_intent_id "
        "HAVING sum(r.amount) > max(i.amount)) t"
    ),
    "date_order_violation": (
        "SELECT count(*) FROM finance_refunds WHERE updated_at < created_at"
    ),
    "future_timestamp": (
        "SELECT count(*) FROM finance_refunds "
        "WHERE created_at > now() + interval '1 day'"
    ),
    "impossible_timestamp": (
        "SELECT count(*) FROM finance_refunds WHERE created_at < '2000-01-01'"
    ),
    "order_non_test_row": (
        "SELECT count(*) FROM orders WHERE is_test_order IS NOT TRUE"
    ),
    "order_address_present": (
        "SELECT count(*) FROM orders WHERE delivery_address <> '[redacted]'"
    ),
    "user_password_present": (
        "SELECT count(*) FROM users WHERE password_hash <> '!de-identified-no-login'"
    ),
}

# These checks describe the *source* data, not the import: a legacy ledger can
# legitimately contain an unbalanced refund journal, and the copy must preserve
# that so the audit can classify it. Everything else would indicate that the
# import itself broke a relation, a count or a redaction.
DATA_QUALITY_CHECKS = frozenset(
    {
        "journal_unbalanced",
        "duplicate_refund_reference",
        "refund_journal_missing",
        "nonpositive_refund_amount",
        "amount_precision",
        "currency_mismatch",
        "refund_exceeds_payment",
        "date_order_violation",
        "future_timestamp",
        "impossible_timestamp",
    }
)


def verify_imported_copy(
    engine: Engine, expected_counts: dict[str, int] | None = None
) -> dict[str, Any]:
    issues: dict[str, int] = {}
    schema = _audit_schema()
    with engine.connect() as conn:
        conn.execute(text(f'SET search_path TO "{schema}", public'))
        for code, sql in {**_ORPHANS, **_OTHER_CHECKS}.items():
            value = int(conn.scalar(text(sql)) or 0)
            if value:
                issues[code] = value
        counts = {}
        for spec in TABLES:
            counts[spec.name] = int(
                conn.scalar(text(f'SELECT count(*) FROM "{schema}".{spec.name}')) or 0
            )
        coverage = {
            "refunds": int(
                conn.scalar(text("SELECT count(*) FROM finance_refunds")) or 0
            ),
            "refund_statuses": _pairs(
                conn,
                "SELECT status, count(*) FROM finance_refunds "
                "GROUP BY status ORDER BY status",
            ),
            "currencies": _pairs(
                conn,
                "SELECT currency, count(*) FROM finance_refunds "
                "GROUP BY currency ORDER BY currency",
            ),
            "years": _pairs(
                conn,
                "SELECT to_char(date_trunc('year', created_at), 'YYYY'), count(*) "
                "FROM finance_refunds GROUP BY 1 ORDER BY 1",
            ),
            "date_range": _single(
                conn,
                "SELECT min(created_at)::text || '..' || max(created_at)::text "
                "FROM finance_refunds",
            ),
            "with_provider_reference": int(
                conn.scalar(
                    text(
                        "SELECT count(*) FROM finance_refunds "
                        "WHERE provider_reference IS NOT NULL"
                    )
                )
                or 0
            ),
            "with_journal": int(
                conn.scalar(
                    text(
                        "SELECT count(*) FROM finance_refunds "
                        "WHERE journal_entry_id IS NOT NULL"
                    )
                )
                or 0
            ),
            "with_approval": int(
                conn.scalar(
                    text(
                        "SELECT count(*) FROM finance_refunds "
                        "WHERE approved_by IS NOT NULL AND approved_at IS NOT NULL"
                    )
                )
                or 0
            ),
            "payment_intents": int(
                conn.scalar(text("SELECT count(*) FROM finance_payment_intents")) or 0
            ),
            "orders": int(conn.scalar(text("SELECT count(*) FROM orders")) or 0),
            "journal_entries": int(
                conn.scalar(text("SELECT count(*) FROM finance_journal_entries")) or 0
            ),
            "journal_lines": int(
                conn.scalar(text("SELECT count(*) FROM finance_journal_lines")) or 0
            ),
        }
        if expected_counts:
            for table, expected in expected_counts.items():
                if counts.get(table) != expected:
                    issues[f"count_mismatch:{table}"] = abs(
                        counts.get(table, 0) - expected
                    )
    introduced = {
        code: value
        for code, value in issues.items()
        if code not in DATA_QUALITY_CHECKS
    }
    return {
        "issues": issues,
        "introduced": introduced,
        "counts": counts,
        "coverage": coverage,
        "clean": not introduced,
    }


def _pairs(conn: Any, sql: str) -> dict[str, int]:
    return {str(key): int(value) for key, value in conn.execute(text(sql))}


def _single(conn: Any, sql: str) -> str | None:
    value = conn.scalar(text(sql))
    return str(value) if value is not None else None


# ---------------------------------------------------------------------------
# Full run
# ---------------------------------------------------------------------------


def run_on_copy(
    *, package_dir: str | Path, target_url: str, confirm_target: str
) -> dict[str, Any]:
    """Verify, load, verify again and audit. Never touches the source."""
    verification = verify_package(package_dir)
    parity = verify_schema_parity(package_dir=package_dir, target_url=target_url)
    manifest, _rows = read_package(package_dir)
    loaded = load_package(
        package_dir=package_dir, target_url=target_url, confirm_target=confirm_target
    )
    schema = _audit_schema()
    engine = create_engine(
        target_url,
        pool_pre_ping=True,
        connect_args={"options": f"-c search_path={schema},public"},
    )
    try:
        integrity = verify_imported_copy(engine, verification["counts"])
        with Session(engine) as session:
            try:
                session.execute(text(f'SET search_path TO "{schema}", public'))
                audit = audit_succeeded_refunds(session)
            finally:
                session.rollback()
    finally:
        engine.dispose()
    report = audit.as_dict()
    return {
        "format": FORMAT,
        "target_database": loaded["target_database"],
        "package": {
            "created_at": manifest["created_at"],
            "schema_revision": manifest["source"]["schema_revision"],
            "scope": manifest["scope"],
            "key_id": manifest["pseudonymization"]["key_id"],
            "rows": verification["counts"],
        },
        "package_issues": verification["issues"],
        "schema_parity": parity,
        "integrity": integrity,
        "audit": {
            "total": report["total"],
            "counts": report["counts"],
            "complete": report["complete"],
            "conclusive": report["conclusive"],
        },
        "limitations": [
            "provider_query_required: every locally verified refund still needs "
            "one read-only PayTabs query before it is treated as settled",
            "ids in the copy are pseudonyms; findings cannot be mapped back to "
            "the source without the key, by design",
            "the copy is an audit projection, not a full database copy; see "
            "manifest.exclusions",
            "the migrated schema only admits orders with is_test_order = true",
        ],
    }


__all__ = [
    "FORMAT",
    "KEY_ENV",
    "DATA_QUALITY_CHECKS",
    "REQUIRED_TABLES",
    "TABLES",
    "AuditCopyError",
    "Pseudonymizer",
    "build_package",
    "guard_source",
    "guard_target",
    "load_key",
    "load_package",
    "read_package",
    "run_on_copy",
    "verify_imported_copy",
    "verify_package",
    "verify_schema_parity",
]


