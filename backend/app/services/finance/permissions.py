"""Finance permission keys and scoped authorization helpers.

The 14-key store permission catalogue is untouched. These nine keys are seeded
only by migration ``e20261121fin`` and can be granted to store roles by a SOFRA
administrator through the existing admin role-permission endpoint. Global
administrators bypass the store check by design.
"""

from __future__ import annotations

import uuid

from fastapi import Depends
from sqlalchemy.orm import Session

from app.api.deps import get_admin_user, get_current_user
from app.db.session import get_db
from app.models.identity import User
from app.services.authorization import AuthorizationDenied, require_store_permission
from app.services.finance.policy import AuthorizationError

FINANCE_PERMISSIONS: dict[str, str] = {
    "finance.ledger.read": "View ledger, journal entries and statements",
    "finance.journal.post": "Post a balanced journal entry",
    "finance.journal.reverse": "Reverse a posted journal entry",
    "finance.payment.manage": "Create, retry and reconcile payments",
    "finance.refund.approve": "Approve refund requests",
    "finance.settlement.approve": "Approve and execute settlement payouts",
    "finance.cod.reconcile": "Reconcile courier cash",
    "finance.report.read": "View financial reports and exports",
    "finance.admin": "Manage chart, periods and financial policy",
}

LEDGER_READ = "finance.ledger.read"
JOURNAL_POST = "finance.journal.post"
JOURNAL_REVERSE = "finance.journal.reverse"
PAYMENT_MANAGE = "finance.payment.manage"
REFUND_APPROVE = "finance.refund.approve"
SETTLEMENT_APPROVE = "finance.settlement.approve"
COD_RECONCILE = "finance.cod.reconcile"
REPORT_READ = "finance.report.read"
FINANCE_ADMIN = "finance.admin"

# Least-privilege grants for scoped store actors. Journal posting/reversal,
# settlements, chart/period administration and courier/customer statements stay
# SOFRA-admin operations. Couriers and customers hold no store-scoped finance
# permission at all; they are subjects, not finance operators.
FINANCE_ROLE_PERMISSION_MATRIX: dict[str, frozenset[str]] = {
    "owner": frozenset(
        {
            LEDGER_READ,
            REPORT_READ,
            PAYMENT_MANAGE,
            REFUND_APPROVE,
            COD_RECONCILE,
        }
    ),
    "manager": frozenset(
        {
            LEDGER_READ,
            REPORT_READ,
            PAYMENT_MANAGE,
            COD_RECONCILE,
        }
    ),
    "order_staff": frozenset(),
    "menu_staff": frozenset(),
}


def require_finance_store_permission(
    session: Session, user: User, store_id: uuid.UUID, permission_key: str
) -> None:
    """Fail closed unless the caller is an admin or holds the scoped key."""
    if permission_key not in FINANCE_PERMISSIONS:
        raise AuthorizationError("Unknown finance permission.")
    try:
        require_store_permission(session, user, store_id, permission_key)
    except AuthorizationDenied as exc:
        raise AuthorizationError("Insufficient finance permissions.") from exc


def get_finance_admin(user: User = Depends(get_admin_user)) -> User:
    """Global admins only; used for chart, periods and policy administration."""
    return user


def get_finance_user(user: User = Depends(get_current_user)) -> User:
    return user


def get_finance_session(session: Session = Depends(get_db)) -> Session:
    return session


__all__ = [
    "FINANCE_PERMISSIONS",
    "FINANCE_ROLE_PERMISSION_MATRIX",
    "LEDGER_READ",
    "JOURNAL_POST",
    "JOURNAL_REVERSE",
    "PAYMENT_MANAGE",
    "REFUND_APPROVE",
    "SETTLEMENT_APPROVE",
    "COD_RECONCILE",
    "REPORT_READ",
    "FINANCE_ADMIN",
    "require_finance_store_permission",
    "get_finance_admin",
    "get_finance_user",
    "get_finance_session",
]
