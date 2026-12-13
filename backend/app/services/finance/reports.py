"""Financial read models. Every figure is derived from posted ledger lines or
from immutable business records; nothing is read from a cached balance.
"""

from __future__ import annotations

import csv
import io
import re
import uuid
from collections import defaultdict
from datetime import datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.finance import (
    FinanceAuditLog,
    FinanceCashHandover,
    FinanceCodCollection,
    FinanceCodReconciliation,
    FinanceCommission,
    FinanceCourierEarning,
    FinanceDiscountAllocation,
    FinanceJournalEntry,
    FinanceJournalLine,
    FinancePaymentIntent,
    FinanceRefund,
    FinanceSettlement,
)
from app.models.orders import Order
from app.services.finance.pdf import render_arabic_pdf
from app.services.finance.persistence import SqlLedgerStore, _aware
from app.services.money import quantize_money

ZERO = Decimal(0)

REPORT_TITLES_AR = {
    "trial-balance": "ميزان المراجعة",
    "revenue": "تقرير الإيرادات",
    "expenses": "تقرير المصروفات",
    "profit-loss": "تقرير الأرباح والخسائر",
    "cash-flow": "تقرير التدفق النقدي",
    "payables": "تقرير المستحققات",
    "audit-log": "سجل التدقيق المالي",
}

REPORT_LABELS_AR = {
    "account": "الحساب",
    "name": "الاسم",
    "debit": "مدين",
    "credit": "دائن",
    "net": "الصافي",
    "amount": "المبلغ",
    "restaurant": "المطعم",
    "courier": "المندوب",
    "total": "الإجمالي",
    "cash_in": "النقد الداخل",
    "cash_out": "النقد الخارج",
    "net_cash_flow": "صافي التدفق النقدي",
    "id": "المعرّف",
    "action": "الإجراء",
    "entity_type": "نوع الكيان",
    "entity_id": "معرّف الكيان",
    "actor": "المستخدم",
    "occurred_at": "الوقت",
}


class FinanceReports:
    def __init__(self, session: Session) -> None:
        self.session = session

    # ------------------------------------------------------------- helpers
    def _lines(self, start: datetime | None, end: datetime | None):
        statement = select(FinanceJournalLine, FinanceJournalEntry).join(
            FinanceJournalEntry,
            FinanceJournalEntry.id == FinanceJournalLine.transaction_id,
        )
        if start is not None:
            statement = statement.where(
                FinanceJournalEntry.occurred_at >= _aware(start)
            )
        if end is not None:
            statement = statement.where(FinanceJournalEntry.occurred_at < _aware(end))
        return list(
            self.session.execute(statement.order_by(FinanceJournalEntry.sequence))
        )

    @staticmethod
    def _movement(lines, predicate) -> Decimal:
        return quantize_money(
            sum(
                (
                    line.amount if predicate(line, entry) else ZERO
                    for line, entry in lines
                ),
                ZERO,
            )
        )

    def _within(self, account: str, side: str):
        return lambda line, entry: line.account_code == account and line.side == side

    def _prefix(self, prefix: str, side: str):
        return lambda line, entry: (
            line.account_code.startswith(prefix) and line.side == side
        )

    def trial_balance(self, as_of: datetime | None = None) -> dict:
        ledger = self._store_ledger()
        trial = ledger.trial_balance(as_of=_aware(as_of) if as_of else None)
        return {
            "balanced": trial.is_balanced,
            "difference": str(trial.difference),
            "rows": [
                {
                    "account": row.account_code,
                    "name": row.account_name,
                    "debit": str(row.debit),
                    "credit": str(row.credit),
                    "net": str(row.net),
                }
                for row in trial.rows
            ],
        }

    def _store_ledger(self):
        from app.services.finance.ledger.service import Ledger

        store = SqlLedgerStore(self.session)
        return Ledger(chart=store.chart(), store=store, actor="reports")

    def _balance(self, code: str) -> Decimal:
        """Zero when the chart has not been seeded yet, ledger value otherwise."""
        from app.services.finance.ledger.errors import LedgerError

        try:
            return self._store_ledger().balance(code)
        except LedgerError:
            return ZERO

    def journal(self, *, start=None, end=None, source_type=None, limit=100, offset=0):
        statement = select(FinanceJournalEntry)
        if start is not None:
            statement = statement.where(
                FinanceJournalEntry.occurred_at >= _aware(start)
            )
        if end is not None:
            statement = statement.where(FinanceJournalEntry.occurred_at < _aware(end))
        if source_type:
            statement = statement.where(FinanceJournalEntry.source_type == source_type)
        total = int(
            self.session.scalar(select(func.count()).select_from(statement.subquery()))
            or 0
        )
        rows = list(
            self.session.scalars(
                statement.order_by(FinanceJournalEntry.sequence.desc())
                .limit(limit)
                .offset(offset)
            )
        )
        return total, [
            {
                "id": str(row.id),
                "sequence": row.sequence,
                "reference": row.reference,
                "source_type": row.source_type,
                "source_id": row.source_id,
                "currency": row.currency,
                "occurred_at": _aware(row.occurred_at).isoformat(),
                "recorded_at": _aware(row.recorded_at).isoformat(),
                "actor": row.actor,
                "reversal_of": str(row.reversal_of) if row.reversal_of else None,
                "reason": row.reason,
                "lines": [
                    {
                        "account": line.account_code,
                        "side": line.side,
                        "amount": str(line.amount),
                        "memo": line.memo,
                    }
                    for line in self.session.scalars(
                        select(FinanceJournalLine)
                        .where(FinanceJournalLine.transaction_id == row.id)
                        .order_by(FinanceJournalLine.line_number)
                    )
                ],
            }
            for row in rows
        ]

    # ------------------------------------------------------------ overview
    def overview(
        self, start: datetime | None = None, end: datetime | None = None
    ) -> dict:
        lines = self._lines(start, end)
        all_lines = self._lines(None, None)
        cash_in = self._movement(lines, self._prefix("cash.", "debit"))
        cash_out = self._movement(lines, self._prefix("cash.", "credit"))
        revenue = self._movement(
            lines, self._prefix("revenue.", "credit")
        ) - self._movement(lines, self._prefix("revenue.", "debit"))
        expense = self._movement(
            lines, self._prefix("expense.", "debit")
        ) - self._movement(lines, self._prefix("expense.", "credit"))
        cash_balance = self._movement(
            all_lines, self._prefix("cash.", "debit")
        ) - self._movement(all_lines, self._prefix("cash.", "credit"))
        receivables = self._balance("receivable.customer")
        payables = quantize_money(
            self._balance("liability.restaurant_payable")
            + self._balance("liability.courier_payable")
        )
        pending = payables
        recent = self.journal(limit=8, start=start, end=end)[1]
        alerts = self.alerts()
        return {
            "period": {
                "from": _aware(start).isoformat() if start else None,
                "to": _aware(end).isoformat() if end else None,
                "currency": "JOD",
            },
            "cash_in": str(cash_in),
            "cash_out": str(cash_out),
            "net_cash_movement": str(quantize_money(cash_in - cash_out)),
            "revenue": str(quantize_money(revenue)),
            "expenses": str(quantize_money(expense)),
            "net_profit": str(quantize_money(revenue - expense)),
            "cash_balance": str(quantize_money(cash_balance)),
            "accounts_receivable": str(receivables),
            "accounts_payable": str(payables),
            "pending_amounts": str(quantize_money(pending)),
            "recent_entries": recent,
            "alerts": alerts,
            "definitions": {
                "cash_in": (
                    "Debits to cash.* accounts in the selected period "
                    "(includes internal transfers)."
                ),
                "cash_out": (
                    "Credits to cash.* accounts in the selected period "
                    "(includes internal transfers)."
                ),
                "revenue": (
                    "Credits less debits on revenue.* accounts "
                    "in the selected period."
                ),
                "expenses": (
                    "Debits less credits on expense.* accounts "
                    "in the selected period."
                ),
                "net_profit": (
                    "Revenue less expenses (accrual basis, " "from journal lines)."
                ),
                "cash_balance": (
                    "Cumulative debits less credits on cash.* accounts "
                    "as of now; not equal to profit."
                ),
                "accounts_receivable": "Ledger balance of receivable.customer.",
                "accounts_payable": (
                    "Ledger balances of restaurant and courier " "payable accounts."
                ),
                "pending_amounts": (
                    "Alias of accounts_payable: unsettled restaurant and courier "
                    "payables from the ledger."
                ),
            },
        }

    def alerts(self) -> list[dict]:
        result: list[dict] = []
        failed = list(
            self.session.scalars(
                select(FinanceSettlement).where(FinanceSettlement.status == "failed")
            )
        )
        for row in failed:
            result.append(
                {
                    "kind": "settlement_failed",
                    "id": str(row.id),
                    "message": "Settlement payout failed and requires review.",
                }
            )
        discrepancies = list(
            self.session.scalars(
                select(FinanceCodReconciliation).where(
                    FinanceCodReconciliation.status == "pending"
                )
            )
        )
        for row in discrepancies:
            result.append(
                {
                    "kind": "cod_pending",
                    "id": str(row.id),
                    "message": (
                        f"COD reconciliation pending: shortage {row.shortage}, "
                        f"overage {row.overage}."
                    ),
                }
            )
        refunds = list(
            self.session.scalars(
                select(FinanceRefund).where(FinanceRefund.status == "failed")
            )
        )
        for row in refunds:
            result.append(
                {
                    "kind": "refund_failed",
                    "id": str(row.id),
                    "message": "Refund processing failed and requires retry.",
                }
            )
        return result

    # -------------------------------------------------------------- reports
    def _grouped(self, start, end, prefix: str, side: str) -> list[dict]:
        lines = self._lines(start, end)
        totals: dict[str, Decimal] = defaultdict(lambda: ZERO)
        for line, entry in lines:
            if line.account_code.startswith(prefix):
                direction = 1 if line.side == side else -1
                totals[line.account_code] += direction * line.amount
        return [
            {"account": code, "amount": str(quantize_money(value))}
            for code, value in sorted(totals.items())
            if value != 0
        ]

    def revenue_report(self, start=None, end=None) -> dict:
        rows = self._grouped(start, end, "revenue.", "credit")
        return {
            "currency": "JOD",
            "rows": rows,
            "total": str(sum((Decimal(r["amount"]) for r in rows), ZERO)),
        }

    def expense_report(self, start=None, end=None) -> dict:
        rows = self._grouped(start, end, "expense.", "debit")
        return {
            "currency": "JOD",
            "rows": rows,
            "total": str(sum((Decimal(r["amount"]) for r in rows), ZERO)),
        }

    def profit_loss(self, start=None, end=None) -> dict:
        revenue = self.revenue_report(start, end)
        expense = self.expense_report(start, end)
        return {
            "currency": "JOD",
            "revenue": revenue["rows"],
            "expenses": expense["rows"],
            "total_revenue": revenue["total"],
            "total_expenses": expense["total"],
            "net_profit": str(
                quantize_money(Decimal(revenue["total"]) - Decimal(expense["total"]))
            ),
        }

    def cash_flow(self, start=None, end=None) -> dict:
        lines = self._lines(start, end)
        inflow = self._movement(lines, self._prefix("cash.", "debit"))
        outflow = self._movement(lines, self._prefix("cash.", "credit"))
        return {
            "currency": "JOD",
            "cash_in": str(inflow),
            "cash_out": str(outflow),
            "net_cash_flow": str(quantize_money(inflow - outflow)),
            "note": "Cash movements include internal transfers between cash accounts.",
        }

    def receivables(self) -> dict:
        return {
            "currency": "JOD",
            "total": str(self._balance("receivable.customer")),
            "basis": (
                "Ledger balance of receivable.customer, reconstructed from entries."
            ),
        }

    def payables(self) -> dict:
        restaurant = self._balance("liability.restaurant_payable")
        courier = self._balance("liability.courier_payable")
        return {
            "currency": "JOD",
            "restaurant": str(restaurant),
            "courier": str(courier),
            "total": str(quantize_money(restaurant + courier)),
            "basis": "Ledger balances, reconstructed from entries.",
        }

    # ----------------------------------------------------------- statements
    def customer_statement(self, customer_id: uuid.UUID) -> dict:
        orders = list(
            self.session.scalars(select(Order).where(Order.customer_id == customer_id))
        )
        order_ids = [row.id for row in orders]
        payments = list(
            self.session.scalars(
                select(FinancePaymentIntent).where(
                    FinancePaymentIntent.customer_id == customer_id
                )
            )
        )
        refunds = (
            list(
                self.session.scalars(
                    select(FinanceRefund).where(FinanceRefund.order_id.in_(order_ids))
                )
            )
            if order_ids
            else []
        )
        discounts = (
            list(
                self.session.scalars(
                    select(FinanceDiscountAllocation).where(
                        FinanceDiscountAllocation.order_id.in_(order_ids)
                    )
                )
            )
            if order_ids
            else []
        )
        paid = sum(
            (
                p.amount
                for p in payments
                if p.status in {"captured", "partially_refunded", "refunded"}
            ),
            ZERO,
        )
        refunded = sum((r.amount for r in refunds if r.status == "succeeded"), ZERO)
        return {
            "customer_id": str(customer_id),
            "currency": "JOD",
            "order_count": len(orders),
            "order_total": str(quantize_money(sum((o.total for o in orders), ZERO))),
            "successful_payments": str(quantize_money(paid)),
            "refunded": str(quantize_money(refunded)),
            "discounts": [
                {
                    "source": d.source_type,
                    "amount": str(d.amount),
                    "borne_by": d.borne_by,
                }
                for d in discounts
            ],
            "timeline": [
                {
                    "kind": "payment",
                    "id": str(p.id),
                    "amount": str(p.amount),
                    "status": p.status,
                }
                for p in payments
            ]
            + [
                {
                    "kind": "refund",
                    "id": str(r.id),
                    "amount": str(r.amount),
                    "status": r.status,
                }
                for r in refunds
            ],
            "note": "Order value is not platform revenue.",
        }

    def restaurant_statement(
        self, store_id: uuid.UUID, branch_id: uuid.UUID | None = None
    ) -> dict:
        statement = select(Order).where(Order.store_id == store_id)
        if branch_id is not None:
            statement = statement.where(Order.branch_id == branch_id)
        orders = list(self.session.scalars(statement))
        order_ids = [row.id for row in orders]
        commissions = (
            list(
                self.session.scalars(
                    select(FinanceCommission).where(
                        FinanceCommission.order_id.in_(order_ids)
                    )
                )
            )
            if order_ids
            else []
        )
        refunds = (
            list(
                self.session.scalars(
                    select(FinanceRefund).where(FinanceRefund.order_id.in_(order_ids))
                )
            )
            if order_ids
            else []
        )
        discounts = (
            list(
                self.session.scalars(
                    select(FinanceDiscountAllocation).where(
                        FinanceDiscountAllocation.order_id.in_(order_ids),
                        FinanceDiscountAllocation.borne_by == "restaurant",
                    )
                )
            )
            if order_ids
            else []
        )
        settlements = list(
            self.session.scalars(
                select(FinanceSettlement).where(FinanceSettlement.store_id == store_id)
            )
        )
        sales = sum(
            (o.total for o in orders if o.payment_status in {"paid", "refunded"}), ZERO
        )
        commission = sum(
            (c.commission_amount for c in commissions if c.status == "accrued"), ZERO
        )
        refunded = sum((r.amount for r in refunds if r.status == "succeeded"), ZERO)
        borne = sum((d.amount for d in discounts), ZERO)
        paid = sum((s.net_due for s in settlements if s.status == "paid"), ZERO)
        returned = sum((s.net_due for s in settlements if s.status == "reversed"), ZERO)
        return {
            "store_id": str(store_id),
            "branch_id": str(branch_id) if branch_id else None,
            "currency": "JOD",
            "sales": str(quantize_money(sales)),
            "commission": str(quantize_money(commission)),
            "refunds": str(quantize_money(refunded)),
            "discounts_borne_by_restaurant": str(quantize_money(borne)),
            "due_to_restaurant": str(
                quantize_money(sales - commission - refunded - borne)
            ),
            "paid": str(quantize_money(paid)),
            "pending": str(
                quantize_money(sales - commission - refunded - borne - paid + returned)
            ),
            "settlements": [
                {
                    "id": str(s.id),
                    "status": s.status,
                    "net_due": str(s.net_due),
                    "from": _aware(s.starts_at).isoformat(),
                    "to": _aware(s.ends_at).isoformat(),
                }
                for s in settlements
            ],
        }

    def courier_statement(self, courier_id: uuid.UUID) -> dict:
        earnings = list(
            self.session.scalars(
                select(FinanceCourierEarning).where(
                    FinanceCourierEarning.courier_id == courier_id
                )
            )
        )
        collections = list(
            self.session.scalars(
                select(FinanceCodCollection).where(
                    FinanceCodCollection.courier_id == courier_id
                )
            )
        )
        handovers = list(
            self.session.scalars(
                select(FinanceCashHandover).where(
                    FinanceCashHandover.courier_id == courier_id
                )
            )
        )
        reconciliations = list(
            self.session.scalars(
                select(FinanceCodReconciliation).where(
                    FinanceCodReconciliation.courier_id == courier_id
                )
            )
        )
        due = sum(
            (
                quantize_money(e.courier_share + e.incentive - e.deduction)
                for e in earnings
                if e.status == "accrued"
            ),
            ZERO,
        )
        paid = sum(
            (
                quantize_money(e.courier_share + e.incentive - e.deduction)
                for e in earnings
                if e.status == "paid"
            ),
            ZERO,
        )
        collected = sum((c.collected_amount for c in collections), ZERO)
        handed = sum((h.handed_amount for h in handovers), ZERO)
        return {
            "courier_id": str(courier_id),
            "currency": "JOD",
            "delivery_count": len(earnings),
            "delivery_value": str(
                quantize_money(sum((e.fee_total for e in earnings), ZERO))
            ),
            "courier_earnings": str(quantize_money(due + paid)),
            "paid": str(quantize_money(paid)),
            "pending": str(quantize_money(due)),
            "cash_collected": str(quantize_money(collected)),
            "cash_handed": str(quantize_money(handed)),
            "cash_in_custody": str(quantize_money(collected - handed)),
            "shortage": str(
                quantize_money(sum((r.shortage for r in reconciliations), ZERO))
            ),
            "overage": str(
                quantize_money(sum((r.overage for r in reconciliations), ZERO))
            ),
            "reconciliations": [
                {
                    "id": str(r.id),
                    "status": r.status,
                    "shortage": str(r.shortage),
                    "overage": str(r.overage),
                }
                for r in reconciliations
            ],
            "handover_audit_count": len(handovers),
        }

    def audit_log(self, *, limit=100, offset=0, action=None) -> dict:
        statement = select(FinanceAuditLog)
        if action:
            statement = statement.where(FinanceAuditLog.action == action)
        total = int(
            self.session.scalar(select(func.count()).select_from(statement.subquery()))
            or 0
        )
        rows = list(
            self.session.scalars(
                statement.order_by(FinanceAuditLog.occurred_at.desc())
                .limit(limit)
                .offset(offset)
            )
        )
        return {
            "total": total,
            "rows": [
                {
                    "id": str(row.id),
                    "action": row.action,
                    "entity_type": row.entity_type,
                    "entity_id": row.entity_id,
                    "actor": row.actor,
                    "reason": row.reason,
                    "occurred_at": _aware(row.occurred_at).isoformat(),
                }
                for row in rows
            ],
        }

    # -------------------------------------------------------------- exports
    @staticmethod
    def _csv_cell(value: object) -> object:
        """Neutralise spreadsheet formula injection without altering numbers."""
        if not isinstance(value, str) or not value:
            return value
        candidate = value.lstrip()
        numeric = re.fullmatch(r"[+-]?\d+(?:\.\d+)?", candidate) is not None
        if candidate.startswith(("=", "@", "\t", "\r")) or (
            candidate.startswith(("+", "-")) and not numeric
        ):
            return "'" + value
        return value

    @classmethod
    def csv_export(cls, rows: list[dict], columns: list[str]) -> bytes:
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow([cls._csv_cell(column) for column in columns])
        for row in rows:
            writer.writerow([cls._csv_cell(row.get(column, "")) for column in columns])
        return b"\xef\xbb\xbf" + buffer.getvalue().encode("utf-8")

    @staticmethod
    def pdf_export(title: str, rows: list[dict], columns: list[str]) -> bytes:
        """Arabic RTL PDF with embedded OFL font and repeating table headers."""
        return render_arabic_pdf(
            REPORT_TITLES_AR.get(title, title),
            rows,
            columns,
            labels=REPORT_LABELS_AR,
        )
