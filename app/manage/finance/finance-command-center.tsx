"use client";

import {
  Activity,
  ArrowLeft,
  BookOpen,
  CheckCircle2,
  CircleAlert,
  Download,
  FileBarChart,
  Landmark,
  Plus,
  Receipt,
  RefreshCw,
  ShieldCheck,
  Wallet,
} from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from "react";

import { requestJson } from "@/app/lib/api";
import {
  FinanceCompositionChart,
  FinanceTrendChart,
  type FinanceChartDatum,
} from "./finance-charts";
import FinanceDataTable, { financeColumnHelper } from "./finance-data-table";
import s from "./finance-command-center.module.css";

const API = "/api/console/finance";

type Tab =
  | "overview"
  | "reports"
  | "journal"
  | "statements"
  | "operations"
  | "audit";

type JournalLine = {
  account: string;
  side: string;
  amount: string;
  memo: string | null;
};

type JournalEntry = {
  id: string;
  sequence: number;
  reference: string;
  source_type: string;
  source_id: string | null;
  currency: string;
  occurred_at: string;
  recorded_at: string;
  actor: string;
  reversal_of: string | null;
  reason: string | null;
  lines: JournalLine[];
};

type Alert = { kind: string; id: string; message: string };

type Overview = {
  period: { from: string | null; to: string | null; currency: string };
  cash_in: string;
  cash_out: string;
  net_cash_movement: string;
  revenue: string;
  expenses: string;
  net_profit: string;
  cash_balance: string;
  accounts_receivable: string;
  accounts_payable: string;
  pending_amounts: string;
  recent_entries: JournalEntry[];
  alerts: Alert[];
  definitions: Record<string, string>;
};

type TrialRow = {
  account: string;
  name: string;
  debit: string;
  credit: string;
  net: string;
};
type TrialBalance = { balanced: boolean; difference: string; rows: TrialRow[] };

type AmountRow = { account: string; amount: string };
type ProfitLoss = {
  currency: string;
  revenue: AmountRow[];
  expenses: AmountRow[];
  total_revenue: string;
  total_expenses: string;
  net_profit: string;
};
type CashFlow = {
  currency: string;
  cash_in: string;
  cash_out: string;
  net_cash_flow: string;
  note: string;
};
type Payables = {
  currency: string;
  restaurant: string;
  courier: string;
  total: string;
  basis: string;
};

type AuditRow = {
  id: string;
  action: string;
  entity_type: string;
  entity_id: string;
  actor: string;
  reason: string | null;
  occurred_at: string;
};

type ChartAccount = {
  id: string;
  code: string;
  name: string;
  account_type: string;
  currency: string;
  is_active: boolean;
};
type Period = {
  id: string;
  name: string;
  starts_at: string;
  ends_at: string;
  status: string;
};

type Collection<T> = { total: number; rows: T[] };
type Statement = Record<string, unknown>;

function message(error: unknown): string {
  return error instanceof Error ? error.message : "تعذّر تنفيذ الطلب.";
}

function money(value: string | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  const amount = Number(value);
  return Number.isFinite(amount) ? `${amount.toFixed(2)} JOD` : `${value} JOD`;
}

function display(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

function at(value: string | null): string {
  if (!value) return "—";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString("ar-JO");
}

function queryString(
  start: string,
  end: string,
  extra: Record<string, string> = {},
): string {
  const params = new URLSearchParams(extra);
  if (start) {
    const from = new Date(`${start}T00:00:00Z`);
    if (!Number.isNaN(from.getTime())) params.set("start", from.toISOString());
  }
  if (end) {
    const to = new Date(`${end}T23:59:59.999Z`);
    if (!Number.isNaN(to.getTime())) params.set("end", to.toISOString());
  }
  const text = params.toString();
  return text ? `?${text}` : "";
}

function chartDatum(label: string, value: string | null | undefined): FinanceChartDatum | null {
  if (typeof value !== "string" || value.trim() === "") return null;
  const numeric = Number(value);
  return Number.isFinite(numeric) ? { label, value: numeric, display: money(value) } : null;
}

function chartData(values: Array<FinanceChartDatum | null>): FinanceChartDatum[] {
  return values.every((value): value is FinanceChartDatum => value !== null) ? values : [];
}

const EMPTY_JOURNAL: JournalEntry[] = [];
const EMPTY_TRIAL: TrialRow[] = [];
const EMPTY_AUDIT: AuditRow[] = [];

const journalHelper = financeColumnHelper<JournalEntry>();
const journalColumns = journalHelper.columns([
  journalHelper.accessor("sequence", { header: "#", cell: (info) => info.getValue() }),
  journalHelper.accessor("reference", {
    header: "المرجع",
    cell: (info) => <span dir="ltr">{info.getValue()}</span>,
    sortFn: "alphanumeric",
  }),
  journalHelper.accessor("occurred_at", {
    header: "التاريخ",
    cell: (info) => at(info.getValue()),
    sortFn: "alphanumeric",
  }),
  journalHelper.accessor("source_type", {
    header: "المصدر",
    cell: (info) => <span dir="ltr">{info.getValue()}</span>,
    sortFn: "alphanumeric",
  }),
  journalHelper.accessor(
    (row) => row.lines.map((line) => `${line.account} ${line.amount}`).join(" | "),
    {
      id: "lines",
      header: "القيود",
      cell: (info) => (
        <span dir="ltr" className={s.cellClamp}>
          {info.getValue()}
        </span>
      ),
      sortFn: "alphanumeric",
    },
  ),
  journalHelper.accessor("actor", {
    header: "المستخدم",
    cell: (info) => <span dir="ltr">{info.getValue()}</span>,
    sortFn: "alphanumeric",
  }),
]);

const trialHelper = financeColumnHelper<TrialRow>();
const trialColumns = trialHelper.columns([
  trialHelper.accessor("account", {
    header: "الحساب",
    cell: (info) => <span dir="ltr">{info.getValue()}</span>,
    sortFn: "alphanumeric",
  }),
  trialHelper.accessor("name", { header: "الاسم", sortFn: "text" }),
  trialHelper.accessor((row) => Number(row.debit), {
    id: "debit",
    header: "مدين",
    cell: (info) => money(info.row.original.debit),
  }),
  trialHelper.accessor((row) => Number(row.credit), {
    id: "credit",
    header: "دائن",
    cell: (info) => money(info.row.original.credit),
  }),
  trialHelper.accessor((row) => Number(row.net), {
    id: "net",
    header: "الصافي",
    cell: (info) => money(info.row.original.net),
  }),
]);

const auditHelper = financeColumnHelper<AuditRow>();
const auditColumns = auditHelper.columns([
  auditHelper.accessor("occurred_at", {
    header: "الوقت",
    cell: (info) => at(info.getValue()),
    sortFn: "alphanumeric",
  }),
  auditHelper.accessor("action", {
    header: "الإجراء",
    cell: (info) => <span dir="ltr">{info.getValue()}</span>,
    sortFn: "alphanumeric",
  }),
  auditHelper.accessor("entity_type", {
    header: "الكيان",
    cell: (info) => <span dir="ltr">{info.getValue()}</span>,
    sortFn: "alphanumeric",
  }),
  auditHelper.accessor("entity_id", {
    header: "المعرّف",
    cell: (info) => <span dir="ltr">{info.getValue()}</span>,
    sortFn: "alphanumeric",
  }),
  auditHelper.accessor("actor", {
    header: "المستخدم",
    cell: (info) => <span dir="ltr">{info.getValue()}</span>,
    sortFn: "alphanumeric",
  }),
  auditHelper.accessor("reason", {
    header: "السبب",
    cell: (info) => info.getValue() ?? "—",
    sortFn: "text",
  }),
]);

function DetailItem({ label, value, ltr = false }: { label: string; value: ReactNode; ltr?: boolean }) {
  return (
    <div className={s.detailItem}>
      <span>{label}</span>
      <strong dir={ltr ? "ltr" : undefined}>{value}</strong>
    </div>
  );
}

function JournalDetails({ entry }: { entry: JournalEntry }) {
  return (
    <div className={s.detailGrid}>
      <DetailItem label="المرجع" value={entry.reference} ltr />
      <DetailItem label="التسلسل" value={entry.sequence} ltr />
      <DetailItem label="الوقت" value={at(entry.occurred_at)} />
      <DetailItem label="التسجيل" value={at(entry.recorded_at)} />
      <DetailItem label="المصدر" value={entry.source_type} ltr />
      <DetailItem label="معرّف المصدر" value={entry.source_id ?? "—"} ltr />
      <DetailItem label="المستخدم" value={entry.actor} ltr />
      <DetailItem label="عكس قيد" value={entry.reversal_of ?? "—"} ltr />
      <DetailItem label="السبب" value={entry.reason ?? "—"} />
      <div className={s.detailLines}>
        <span>سطور القيد</span>
        {entry.lines.map((line, index) => (
          <div className={s.line} key={`${entry.id}-${index}`}>
            <span dir="ltr">{line.account}</span>
            <span className={line.side === "debit" ? s.debit : s.credit}>
              {line.side === "debit" ? "مدين" : "دائن"}
            </span>
            <strong dir="ltr">{money(line.amount)}</strong>
            <span>{line.memo ?? "—"}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

function TrialDetails({ row }: { row: TrialRow }) {
  return (
    <div className={s.detailGrid}>
      <DetailItem label="الحساب" value={row.account} ltr />
      <DetailItem label="الاسم" value={row.name} />
      <DetailItem label="مدين" value={money(row.debit)} />
      <DetailItem label="دائن" value={money(row.credit)} />
      <DetailItem label="الصافي" value={money(row.net)} />
    </div>
  );
}

function AuditDetails({ row }: { row: AuditRow }) {
  return (
    <div className={s.detailGrid}>
      <DetailItem label="الوقت" value={at(row.occurred_at)} />
      <DetailItem label="الإجراء" value={row.action} ltr />
      <DetailItem label="نوع الكيان" value={row.entity_type} ltr />
      <DetailItem label="معرّف الكيان" value={row.entity_id} ltr />
      <DetailItem label="المستخدم" value={row.actor} ltr />
      <DetailItem label="السبب" value={row.reason ?? "—"} />
    </div>
  );
}

const renderJournalDetails = (entry: JournalEntry) => <JournalDetails entry={entry} />;
const renderTrialDetails = (row: TrialRow) => <TrialDetails row={row} />;
const renderAuditDetails = (row: AuditRow) => <AuditDetails row={row} />;

export default function FinanceCommandCenter() {
  const [tab, setTab] = useState<Tab>("overview");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [overview, setOverview] = useState<Overview | null>(null);
  const [trial, setTrial] = useState<TrialBalance | null>(null);
  const [profitLoss, setProfitLoss] = useState<ProfitLoss | null>(null);
  const [cashFlow, setCashFlow] = useState<CashFlow | null>(null);
  const [payables, setPayables] = useState<Payables | null>(null);
  const [receivables, setReceivables] = useState<{ total: string } | null>(null);
  const [journal, setJournal] = useState<Collection<JournalEntry>>({
    total: 0,
    rows: [],
  });
  const [audit, setAudit] = useState<Collection<AuditRow>>({ total: 0, rows: [] });
  const [chart, setChart] = useState<ChartAccount[]>([]);
  const [periods, setPeriods] = useState<Period[]>([]);

  const [statementKind, setStatementKind] = useState<
    "restaurant" | "courier" | "customer"
  >("restaurant");
  const [statementId, setStatementId] = useState("");
  const [statement, setStatement] = useState<Statement | null>(null);

  const trendData = chartData(
    overview
      ? [
          chartDatum("الإيرادات", overview.revenue),
          chartDatum("المصروفات", overview.expenses),
          chartDatum("صافي الربح", overview.net_profit),
          chartDatum("حركة النقد", overview.net_cash_movement),
        ]
      : [],
  );
  const payablesData = chartData(
    payables
      ? [
          chartDatum("مطاعم", payables.restaurant),
          chartDatum("مندوبون", payables.courier),
        ]
      : [],
  );

  const loadAll = useCallback(async (options: { showBusy?: boolean } = {}) => {
    if (options.showBusy !== false) {
      setBusy(true);
      setError(null);
    }
    try {
      const query = queryString(start, end);
      const [
        overviewData,
        trialData,
        profitData,
        cashData,
        payablesData,
        receivablesData,
        journalData,
        auditData,
        chartData,
        periodsData,
      ] = await Promise.all([
        requestJson<Overview>(`${API}/reports/overview${query}`),
        requestJson<TrialBalance>(`${API}/reports/trial-balance`),
        requestJson<ProfitLoss>(`${API}/reports/profit-loss${query}`),
        requestJson<CashFlow>(`${API}/reports/cash-flow${query}`),
        requestJson<Payables>(`${API}/reports/payables`),
        requestJson<{ total: string }>(`${API}/reports/receivables`),
        requestJson<Collection<JournalEntry>>(`${API}/journal?limit=50`),
        requestJson<Collection<AuditRow>>(`${API}/audit-log?limit=50`),
        requestJson<ChartAccount[]>(`${API}/chart`),
        requestJson<Period[]>(`${API}/periods`),
      ]);
      setOverview(overviewData);
      setTrial(trialData);
      setProfitLoss(profitData);
      setCashFlow(cashData);
      setPayables(payablesData);
      setReceivables(receivablesData);
      setJournal(journalData);
      setAudit(auditData);
      setChart(chartData);
      setPeriods(periodsData);
    } catch (caught) {
      setError(message(caught));
    } finally {
      setBusy(false);
    }
  }, [start, end]);

  useEffect(() => {
    let active = true;
    // Defer the initial fetch outside the effect body so React can commit the
    // first render before any async state updates arrive.
    void Promise.resolve().then(() => {
      if (active) return loadAll({ showBusy: false });
    });
    return () => {
      active = false;
    };
  }, [loadAll]);

  async function mutate(path: string, body?: unknown, success?: string) {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await requestJson(`${API}${path}`, {
        method: "POST",
        ...(body === undefined ? {} : { body: JSON.stringify(body) }),
      });
      setNotice(success ?? "تم تنفيذ العملية.");
      await loadAll();
    } catch (caught) {
      setError(message(caught));
    } finally {
      setBusy(false);
    }
  }

  async function downloadReport(kind: string, format: "csv" | "pdf") {
    setBusy(true);
    setError(null);
    try {
      const response = await fetch(
        `${API}/exports/${kind}${queryString(start, end, { format })}`,
        { cache: "no-store" },
      );
      if (!response.ok) {
        const payload: unknown = await response.json().catch(() => null);
        const detail =
          typeof payload === "object" &&
          payload !== null &&
          "detail" in payload
            ? String((payload as { detail: unknown }).detail)
            : "تعذّر تنزيل التقرير.";
        throw new Error(detail);
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `${kind}.${format}`;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(url);
      setNotice("تم تنزيل التقرير.");
    } catch (caught) {
      setError(message(caught));
    } finally {
      setBusy(false);
    }
  }

  async function loadStatement() {
    const id = statementId.trim();
    if (!id) {
      setError("أدخل معرّف الطرف أولاً.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      setStatement(
        await requestJson<Statement>(
          `${API}/reports/${statementKind}/${encodeURIComponent(id)}`,
        ),
      );
    } catch (caught) {
      setError(message(caught));
    } finally {
      setBusy(false);
    }
  }

  async function postJournal(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const amount = String(form.get("amount") ?? "").trim();
    await mutate(
      "/journal",
      {
        reference: String(form.get("reference") ?? "").trim(),
        postings: [
          {
            account: String(form.get("debit_account") ?? "").trim(),
            side: "debit",
            amount,
          },
          {
            account: String(form.get("credit_account") ?? "").trim(),
            side: "credit",
            amount,
          },
        ],
        idempotency_key: String(form.get("idempotency_key") ?? "").trim(),
        source_type: String(form.get("source_type") ?? "manual").trim() || "manual",
      },
      "تم ترحيل القيد بنجاح.",
    );
  }

  async function requestRefund(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    await mutate(
      "/refunds",
      {
        payment_intent_id: String(form.get("payment_intent_id") ?? "").trim(),
        amount: String(form.get("amount") ?? "").trim(),
        reason: String(form.get("reason") ?? "").trim(),
        commission_policy: String(form.get("commission_policy") ?? "reverse"),
        idempotency_key: String(form.get("idempotency_key") ?? "").trim(),
      },
      "أُنشئ طلب الاسترداد.",
    );
  }

  async function approveRefund(id: string) {
    await mutate(`/refunds/${encodeURIComponent(id)}/approve`, undefined, "تمت الموافقة على الاسترداد.");
  }

  async function processRefund(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const providerReference = String(form.get("provider_reference") ?? "").trim();
    const failureCode = String(form.get("failure_code") ?? "").trim();
    const body: Record<string, string> = {};
    if (providerReference) body.provider_reference = providerReference;
    if (failureCode) body.failure_code = failureCode;
    await mutate(
      `/refunds/${encodeURIComponent(String(form.get("refund_id") ?? "").trim())}/process`,
      body,
      "تمت معالجة الاسترداد.",
    );
  }

  async function createPeriod(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const starts = new Date(String(form.get("starts_at") ?? ""));
    const ends = new Date(String(form.get("ends_at") ?? ""));
    await mutate(
      "/periods",
      {
        name: String(form.get("name") ?? "").trim(),
        starts_at: starts.toISOString(),
        ends_at: ends.toISOString(),
      },
      "أُنشئت الفترة المالية.",
    );
  }

  async function createIncomeExpense(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const occurred = new Date(String(form.get("occurred_at") ?? ""));
    await mutate(
      "/income-expense",
      {
        kind: String(form.get("kind") ?? "revenue"),
        category: String(form.get("category") ?? "").trim(),
        description: String(form.get("description") ?? "").trim(),
        amount: String(form.get("amount") ?? "").trim(),
        funding: String(form.get("funding") ?? "cash"),
        occurred_at: occurred.toISOString(),
        account_code: String(form.get("account_code") ?? "").trim(),
        reference: String(form.get("reference") ?? "").trim() || null,
        idempotency_key: String(form.get("idempotency_key") ?? "").trim(),
      },
      "أُنشئ السجل ويمكن مراجعته قبل الترحيل.",
    );
  }

  const tabs: Array<{ key: Tab; label: string; icon: typeof Activity }> = [
    { key: "overview", label: "نظرة عامة", icon: Activity },
    { key: "reports", label: "التقارير", icon: FileBarChart },
    { key: "journal", label: "دفتر اليومية", icon: BookOpen },
    { key: "statements", label: "كشوف الأطراف", icon: Receipt },
    { key: "operations", label: "العمليات", icon: Landmark },
    { key: "audit", label: "سجل التدقيق", icon: ShieldCheck },
  ];

  return (
    <div dir="rtl" className={s.page}>
      <header className={s.header}>
        <div>
          <p className={s.eyebrow}>إدارة سُفرة / المركز المالي</p>
          <h1>المركز المالي</h1>
          <p className={s.muted}>
            كل الأرقام مشتقة من قيود الدفتر المزدوج، بالدينار الأردني، دون أرصدة مخزّنة مؤقتاً.
          </p>
        </div>
        <div className={s.headerActions}>
          <a className={s.back} href="/manage">
            <ArrowLeft size={16} /> العودة للإدارة
          </a>
          <button
            className={s.refreshButton}
            onClick={() => void loadAll()}
            disabled={busy}
            type="button"
          >
            <RefreshCw size={16} className={busy ? s.spin : undefined} /> تحديث
          </button>
        </div>
      </header>

      <div className={s.holdBanner} role="note">
        <ShieldCheck size={18} />
        <span>
          هذه اللوحة للمراجعة والتشغيل غير الإنتاجي. تفعيل الأموال الحقيقية يتطلب بيانات مزوّد دفع واعتماد
          المحاسب للخطة والمعدلات وسياسات الاسترداد والخصم والكاش عند الاستلام.
        </span>
      </div>

      <nav className={s.tabs} aria-label="أقسام المركز المالي">
        {tabs.map(({ key, label, icon: Icon }) => (
          <button
            key={key}
            type="button"
            className={tab === key ? s.tabActive : s.tab}
            onClick={() => setTab(key)}
          >
            <Icon size={17} /> {label}
          </button>
        ))}
      </nav>

      <section className={s.filterBar}>
        <label className={s.field}>
          <span>من تاريخ</span>
          <input type="date" value={start} onChange={(event) => setStart(event.target.value)} />
        </label>
        <label className={s.field}>
          <span>إلى تاريخ</span>
          <input type="date" value={end} onChange={(event) => setEnd(event.target.value)} />
        </label>
        <span className={s.filterNote}>يُطبّق النطاق على التقارير ونظرة عامة فور تغييره.</span>
      </section>

      {error && (
        <div className={s.error} role="alert">
          <CircleAlert size={18} /> {error}
        </div>
      )}
      {notice && (
        <div className={s.notice} role="status">
          <CheckCircle2 size={18} /> {notice}
        </div>
      )}

      {tab === "overview" && (
        <section className={s.grid}>
          <div className={s.cardWide}>
            <div className={s.cardHead}>
              <h2>مؤشرات الفترة</h2>
              <span className={s.pill}>{overview?.period.currency ?? "JOD"}</span>
            </div>
            <div className={s.statGrid}>
              <Metric label="الإيرادات" value={money(overview?.revenue)} />
              <Metric label="المصروفات" value={money(overview?.expenses)} />
              <Metric label="صافي الربح" value={money(overview?.net_profit)} />
              <Metric label="حركة النقد" value={money(overview?.net_cash_movement)} />
              <Metric label="رصيد النقد" value={money(overview?.cash_balance)} />
              <Metric label="الذمم المدينة" value={money(overview?.accounts_receivable)} />
              <Metric label="الذمم الدائنة" value={money(overview?.accounts_payable)} />
              <Metric label="مبالغ معلّقة" value={money(overview?.pending_amounts)} />
            </div>
          </div>

          <div className={s.cardWide}>
            <div className={s.cardHead}>
              <h2>اتجاهات الفترة من الدفتر</h2>
              <span className={s.pill}>{overview?.period.currency ?? "JOD"}</span>
            </div>
            <FinanceTrendChart
              data={trendData}
              label="رسم بياني للإيرادات والمصروفات وصافي الربح وحركة النقد بالدينار الأردني"
            />
          </div>

          <div className={s.card}>
            <div className={s.cardHead}>
              <h2>تنبيهات تحتاج مراجعة</h2>
              <span className={s.pill}>{overview?.alerts.length ?? 0}</span>
            </div>
            {overview?.alerts.length ? (
              <ul className={s.alerts}>
                {overview.alerts.map((alert) => (
                  <li key={`${alert.kind}-${alert.id}`}>
                    <strong>{alert.kind}</strong>
                    <span>{alert.message}</span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className={s.empty}>لا توجد تنبيهات مفتوحة.</p>
            )}
          </div>

          <div className={s.card}>
            <div className={s.cardHead}>
              <h2>المستحققات حسب الطرف</h2>
              <span className={s.pill}>{payables?.currency ?? "JOD"}</span>
            </div>
            <FinanceCompositionChart
              data={payablesData}
              label="رسم دائري لقيمة المستحققات للمطاعم والمندوبين بالدينار الأردني"
            />
          </div>

          <div className={s.cardWide}>
            <div className={s.cardHead}>
              <h2>آخر القيود</h2>
              <button className={s.linkButton} type="button" onClick={() => setTab("journal")}>
                عرض الكل
              </button>
            </div>
            <FinanceDataTable
              caption="آخر قيود اليومية"
              columns={journalColumns}
              data={overview?.recent_entries ?? EMPTY_JOURNAL}
              getRowId={(entry) => entry.id}
              renderDetails={renderJournalDetails}
              searchPlaceholder="بحث في آخر القيود"
              pageSize={5}
            />
          </div>
        </section>
      )}

      {tab === "reports" && (
        <section className={s.grid}>
          <div className={s.card}>
            <div className={s.cardHead}>
              <h2>ميزان المراجعة</h2>
              <span className={trial?.balanced ? s.okPill : s.warnPill}>
                {trial?.balanced ? "متوازن" : "غير متوازن"}
              </span>
            </div>
            <FinanceDataTable
              caption="ميزان المراجعة"
              columns={trialColumns}
              data={trial?.rows ?? EMPTY_TRIAL}
              getRowId={(row) => row.account}
              renderDetails={renderTrialDetails}
              searchPlaceholder="بحث في الحسابات"
            />
          </div>

          <div className={s.card}>
            <div className={s.cardHead}>
              <h2>الربح والخسارة</h2>
              <span className={s.pill}>{profitLoss?.currency ?? "JOD"}</span>
            </div>
            <div className={s.statGridSmall}>
              <Metric label="إجمالي الإيراد" value={money(profitLoss?.total_revenue)} />
              <Metric label="إجمالي المصروف" value={money(profitLoss?.total_expenses)} />
              <Metric label="صافي الربح" value={money(profitLoss?.net_profit)} />
            </div>
            <AmountRows rows={profitLoss?.revenue ?? []} title="بنود الإيراد" />
            <AmountRows rows={profitLoss?.expenses ?? []} title="بنود المصروف" />
          </div>

          <div className={s.card}>
            <div className={s.cardHead}>
              <h2>التدفق النقدي</h2>
            </div>
            <div className={s.statGridSmall}>
              <Metric label="داخل" value={money(cashFlow?.cash_in)} />
              <Metric label="خارج" value={money(cashFlow?.cash_out)} />
              <Metric label="الصافي" value={money(cashFlow?.net_cash_flow)} />
            </div>
            <p className={s.muted}>{cashFlow?.note}</p>
          </div>

          <div className={s.card}>
            <div className={s.cardHead}>
              <h2>الذمم</h2>
            </div>
            <div className={s.statGridSmall}>
              <Metric label="مدينة" value={money(receivables?.total)} />
              <Metric label="دائنة — مطاعم" value={money(payables?.restaurant)} />
              <Metric label="دائنة — مندوبون" value={money(payables?.courier)} />
              <Metric label="الإجمالي" value={money(payables?.total)} />
            </div>
          </div>

          <div className={s.cardWide}>
            <div className={s.cardHead}>
              <h2>التصدير</h2>
              <span className={s.muted}>CSV بترميز UTF-8-BOM، وPDF عربي قابل للبحث.</span>
            </div>
            <div className={s.exportGrid}>
              {[
                ["trial-balance", "ميزان المراجعة"],
                ["profit-loss", "الربح والخسارة"],
                ["cash-flow", "التدفق النقدي"],
                ["payables", "الذمم الدائنة"],
                ["audit-log", "سجل التدقيق"],
              ].map(([kind, label]) => (
                <div className={s.exportRow} key={kind}>
                  <span>{label}</span>
                  <div className={s.exportActions}>
                    <button type="button" onClick={() => void downloadReport(kind, "csv")}>
                      <Download size={14} /> CSV
                    </button>
                    <button type="button" onClick={() => void downloadReport(kind, "pdf")}>
                      <Download size={14} /> PDF
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </section>
      )}

      {tab === "journal" && (
        <section className={s.cardWide}>
          <div className={s.cardHead}>
            <h2>دفتر اليومية</h2>
            <span className={s.pill}>{journal.total} قيد</span>
          </div>
          <FinanceDataTable
            caption="قيود اليومية"
            columns={journalColumns}
            data={journal.rows.length ? journal.rows : EMPTY_JOURNAL}
            getRowId={(entry) => entry.id}
            renderDetails={renderJournalDetails}
            searchPlaceholder="بحث في المرجع أو الحساب أو المستخدم"
          />
        </section>
      )}

      {tab === "statements" && (
        <section className={s.grid}>
          <div className={s.card}>
            <div className={s.cardHead}>
              <h2>كشف طرف</h2>
            </div>
            <div className={s.statementForm}>
              <label className={s.field}>
                <span>نوع الطرف</span>
                <select
                  value={statementKind}
                  onChange={(event) =>
                    setStatementKind(
                      event.target.value as "restaurant" | "courier" | "customer",
                    )
                  }
                >
                  <option value="restaurant">مطعم</option>
                  <option value="courier">مندوب</option>
                  <option value="customer">عميل</option>
                </select>
              </label>
              <label className={s.field}>
                <span>المعرّف</span>
                <input
                  dir="ltr"
                  value={statementId}
                  onChange={(event) => setStatementId(event.target.value)}
                  placeholder="uuid"
                />
              </label>
              <button
                className={s.primaryButton}
                type="button"
                onClick={() => void loadStatement()}
                disabled={busy}
              >
                تحميل الكشف
              </button>
            </div>
            <p className={s.muted}>
              كشف المطعم يتطلب صلاحية finance.report.read على المتجر؛ بقية الكشوفات للمديرين.
            </p>
          </div>
          <div className={s.cardWide}>
            <div className={s.cardHead}>
              <h2>النتيجة</h2>
            </div>
            {statement ? (
              <div className={s.statementGrid}>
                {Object.entries(statement).map(([key, value]) => (
                  <div className={s.statementItem} key={key}>
                    <span>{key}</span>
                    <strong dir="auto">{display(value)}</strong>
                  </div>
                ))}
              </div>
            ) : (
              <p className={s.empty}>اختر طرفاً ثم اضغط تحميل الكشف.</p>
            )}
          </div>
        </section>
      )}

      {tab === "operations" && (
        <section className={s.grid}>
          <div className={s.card}>
            <div className={s.cardHead}>
              <h2>قيد يومية يدوي</h2>
              <span className={s.pill}>مدير عام فقط</span>
            </div>
            <form className={s.form} onSubmit={(event) => void postJournal(event)}>
              <FormField name="reference" label="المرجع" required />
              <div className={s.formRow}>
                <FormField name="debit_account" label="حساب المدين" dir="ltr" required />
                <FormField name="credit_account" label="حساب الدائن" dir="ltr" required />
              </div>
              <FormField name="amount" label="المبلغ" dir="ltr" placeholder="0.000" required />
              <div className={s.formRow}>
                <FormField name="idempotency_key" label="مفتاح التكرار" dir="ltr" required />
                <FormField name="source_type" label="نوع المصدر" dir="ltr" defaultValue="manual" />
              </div>
              <button className={s.primaryButton} type="submit" disabled={busy}>
                <Plus size={16} /> ترحيل القيد
              </button>
            </form>
          </div>

          <div className={s.card}>
            <div className={s.cardHead}>
              <h2>طلب استرداد</h2>
              <Wallet size={18} />
            </div>
            <form className={s.form} onSubmit={(event) => void requestRefund(event)}>
              <FormField name="payment_intent_id" label="معرّف محاولة الدفع" dir="ltr" required />
              <FormField name="amount" label="المبلغ" dir="ltr" placeholder="0.000" required />
              <FormField name="reason" label="السبب" required />
              <div className={s.formRow}>
                <label className={s.field}>
                  <span>سياسة العمولة</span>
                  <select name="commission_policy" defaultValue="reverse">
                    <option value="reverse">عكس العمولة</option>
                    <option value="keep">الاحتفاظ بالعمولة</option>
                  </select>
                </label>
                <FormField name="idempotency_key" label="مفتاح التكرار" dir="ltr" required />
              </div>
              <button className={s.primaryButton} type="submit" disabled={busy}>
                <Plus size={16} /> إنشاء الطلب
              </button>
            </form>
          </div>

          <div className={s.card}>
            <div className={s.cardHead}>
              <h2>اعتماد ومعالجة الاسترداد</h2>
            </div>
            <div className={s.inlineForm}>
              <input dir="ltr" id="approve-refund-id" placeholder="معرّف الاسترداد" />
              <button
                className={s.secondaryButton}
                type="button"
                disabled={busy}
                onClick={() => {
                  const value = document.getElementById("approve-refund-id") as HTMLInputElement | null;
                  if (value?.value.trim()) void approveRefund(value.value.trim());
                }}
              >
                اعتماد
              </button>
            </div>
            <form className={s.form} onSubmit={(event) => void processRefund(event)}>
              <FormField name="refund_id" label="معرّف الاسترداد" dir="ltr" required />
              <div className={s.formRow}>
                <FormField name="provider_reference" label="مرجع المزوّد" dir="ltr" />
                <FormField name="failure_code" label="رمز الفشل" dir="ltr" />
              </div>
              <button className={s.primaryButton} type="submit" disabled={busy}>
                معالجة
              </button>
            </form>
          </div>

          <div className={s.card}>
            <div className={s.cardHead}>
              <h2>الفترات والخطة</h2>
            </div>
            <div className={s.inlineList}>
              {chart.length === 0 ? (
                <p className={s.empty}>الخطة غير مزروعة.</p>
              ) : (
                <p className={s.muted}>{chart.length} حساباً في الخطة المعتمدة.</p>
              )}
              <button
                className={s.secondaryButton}
                type="button"
                disabled={busy}
                onClick={() => void mutate("/chart/seed", undefined, "تم التحقق من الخطة.")}
              >
                زرع الخطة
              </button>
            </div>
            <form className={s.form} onSubmit={(event) => void createPeriod(event)}>
              <FormField name="name" label="اسم الفترة" required />
              <div className={s.formRow}>
                <FormField name="starts_at" label="البداية" type="datetime-local" required />
                <FormField name="ends_at" label="النهاية" type="datetime-local" required />
              </div>
              <button className={s.primaryButton} type="submit" disabled={busy}>
                <Plus size={16} /> إنشاء فترة
              </button>
            </form>
            <div className={s.inlineList}>
              {periods.map((period) => (
                <div className={s.periodRow} key={period.id}>
                  <span>{period.name}</span>
                  <span className={period.status === "open" ? s.okPill : s.warnPill}>
                    {period.status === "open" ? "مفتوحة" : "مغلقة"}
                  </span>
                  {period.status === "open" && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        void mutate(`/periods/${period.id}/close`, undefined, "تم إغلاق الفترة.")
                      }
                    >
                      إغلاق
                    </button>
                  )}
                </div>
              ))}
            </div>
          </div>

          <div className={s.cardWide}>
            <div className={s.cardHead}>
              <h2>إيراد أو مصروف</h2>
              <span className={s.pill}>ينشأ كمسودة ثم يُعتمد ويرحّل</span>
            </div>
            <form className={s.formGrid} onSubmit={(event) => void createIncomeExpense(event)}>
              <label className={s.field}>
                <span>النوع</span>
                <select name="kind" defaultValue="revenue">
                  <option value="revenue">إيراد</option>
                  <option value="expense">مصروف</option>
                </select>
              </label>
              <FormField name="category" label="الفئة" dir="ltr" required />
              <FormField name="description" label="الوصف" required />
              <FormField name="amount" label="المبلغ" dir="ltr" placeholder="0.000" required />
              <label className={s.field}>
                <span>التمويل</span>
                <select name="funding" defaultValue="cash">
                  <option value="cash">نقد</option>
                  <option value="payable">دائن</option>
                  <option value="receivable">مدين</option>
                </select>
              </label>
              <FormField name="account_code" label="رمز الحساب" dir="ltr" required />
              <FormField name="occurred_at" label="التاريخ" type="datetime-local" required />
              <FormField name="reference" label="المرجع" dir="ltr" />
              <FormField name="idempotency_key" label="مفتاح التكرار" dir="ltr" required />
              <button className={s.primaryButton} type="submit" disabled={busy}>
                <Plus size={16} /> إنشاء
              </button>
            </form>
          </div>
        </section>
      )}

      {tab === "audit" && (
        <section className={s.cardWide}>
          <div className={s.cardHead}>
            <h2>سجل التدقيق المالي</h2>
            <span className={s.pill}>{audit.total} حدثاً</span>
          </div>
          <FinanceDataTable
            caption="سجل التدقيق المالي"
            columns={auditColumns}
            data={audit.rows.length ? audit.rows : EMPTY_AUDIT}
            getRowId={(row) => row.id}
            renderDetails={renderAuditDetails}
            searchPlaceholder="بحث في الإجراء أو الكيان أو المستخدم"
          />
        </section>
      )}
    </div>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className={s.metric}>
      <span>{label}</span>
      <strong dir="ltr">{value}</strong>
    </div>
  );
}

function AmountRows({ rows, title }: { rows: AmountRow[]; title: string }) {
  if (!rows.length) return null;
  return (
    <div className={s.amountRows}>
      <h3>{title}</h3>
      {rows.map((row) => (
        <div className={s.amountRow} key={row.account}>
          <span dir="ltr">{row.account}</span>
          <strong dir="ltr">{money(row.amount)}</strong>
        </div>
      ))}
    </div>
  );
}

function FormField({
  name,
  label,
  dir,
  placeholder,
  required,
  type = "text",
  defaultValue,
}: {
  name: string;
  label: string;
  dir?: "ltr" | "rtl";
  placeholder?: string;
  required?: boolean;
  type?: string;
  defaultValue?: string;
}) {
  return (
    <label className={s.field}>
      <span>{label}</span>
      <input
        name={name}
        type={type}
        dir={dir}
        placeholder={placeholder}
        required={required}
        defaultValue={defaultValue}
      />
    </label>
  );
}
