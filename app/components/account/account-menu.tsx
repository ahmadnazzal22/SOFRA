"use client";

import { LogOut, Mail, Phone, Sparkles, User, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  fetchAllOrders,
  fetchLoyaltyAccount,
  summarizeOrders,
  updateMyProfile,
} from "@/app/lib/account";
import { formatInteger } from "@/app/lib/format";
import type { CustomerUser, LoyaltyAccount, OrderSummary } from "@/app/lib/types";
import type { Locale } from "@/app/lib/locale";
import { Button } from "@/app/components/ui/button";
import "./account.css";

const TEXT = {
  ar: {
    account: "الحساب",
    panelTitle: "حسابي",
    profileTitle: "الملف الشخصي",
    name: "الاسم الكامل",
    namePlaceholder: "اسمك كما تحب أن يظهر",
    phone: "رقم الهاتف",
    email: "البريد الإلكتروني",
    notRegistered: "غير مسجّل",
    save: "حفظ التعديلات",
    saving: "جارٍ الحفظ…",
    saved: "تم حفظ التعديلات.",
    nameRequired: "الاسم الكامل مطلوب.",
    saveError: "تعذّر حفظ التعديلات. جرّب مرة أخرى.",
    summaryTitle: "ملخص الطلبات والنقاط",
    total: "إجمالي الطلبات",
    successful: "ناجحة",
    failed: "فاشلة",
    points: "رصيد النقاط",
    summaryLoading: "جارٍ قراءة سجل طلباتك…",
    ordersError: "تعذّر تحميل سجل الطلبات الآن.",
    pointsError: "تعذّر تحميل رصيد النقاط الآن.",
    retry: "إعادة المحاولة",
    summaryRule:
      "الناجحة: طلبات سلّمت فعلاً. الفاشلة: تعذّر التسليم أو رُفضت. الطلبات الملغاة أو المعلّقة لا تُحتسب ناجحة ولا فاشلة.",
    summaryNote: "الأعداد من سجل طلباتك الفعلي، والنقاط من رصيد حسابك.",
    loyaltyRules: "قواعد النقاط",
    minRedeem: "أقل رصيد للاستبدال",
    expiry: "صلاحية النقاط",
    days: "يوم",
    pointValue: "قيمة النقطة",
    tier: "المستوى",
    noTier: "لا يوجد مستوى بعد",
    logout: "تسجيل الخروج",
    close: "إغلاق",
    unverified: "جلسة غير مؤكدة",
  },
  en: {
    account: "Account",
    panelTitle: "My account",
    profileTitle: "Profile",
    name: "Full name",
    namePlaceholder: "The name you want shown",
    phone: "Phone number",
    email: "Email",
    notRegistered: "Not registered",
    save: "Save changes",
    saving: "Saving…",
    saved: "Changes saved.",
    nameRequired: "A full name is required.",
    saveError: "Couldn't save the changes. Try again.",
    summaryTitle: "Orders and points",
    total: "Total orders",
    successful: "Successful",
    failed: "Failed",
    points: "Points balance",
    summaryLoading: "Reading your order history…",
    ordersError: "Couldn't load your orders right now.",
    pointsError: "Couldn't load your points right now.",
    retry: "Try again",
    summaryRule:
      "Successful: orders that were actually delivered. Failed: delivery failed or rejected. Cancelled or in-flight orders count as neither.",
    summaryNote: "Counts come from your real order history; points come from your account balance.",
    loyaltyRules: "Points rules",
    minRedeem: "Minimum to redeem",
    expiry: "Points expiry",
    days: "days",
    pointValue: "Point value",
    tier: "Tier",
    noTier: "No tier yet",
    logout: "Sign out",
    close: "Close",
    unverified: "Unverified session",
  },
} as const;

const MAX_NAME = 120;

function Stat({
  label,
  value,
  tone,
}: {
  label: string;
  value: string;
  tone?: "success" | "failed" | "points";
}) {
  return (
    <div className="acct-stat">
      <span
        className={`acct-statValue${tone ? ` acct-statValue--${tone}` : ""}`}
        dir="ltr"
      >
        {value}
      </span>
      <span className="acct-statLabel">{label}</span>
    </div>
  );
}

/**
 * The account circle: the customer's name (or account number) sits above it,
 * and pressing it opens the profile panel with the editable profile, the order
 * summary and the real points balance.
 */
export function AccountMenu({
  user,
  locale,
  onLogout,
  onProfileUpdated,
}: {
  user: CustomerUser;
  locale: Locale;
  onLogout: () => void;
  onProfileUpdated: (updated: CustomerUser) => void;
}) {
  const text = TEXT[locale];
  const [open, setOpen] = useState(false);
  const [name, setName] = useState(user.full_name?.trim() ?? "");
  // Adjust the editable draft during render when the account changes (the
  // supported alternative to a synchronising effect).
  const [nameSource, setNameSource] = useState(user.full_name ?? null);
  if ((user.full_name ?? null) !== nameSource) {
    setNameSource(user.full_name ?? null);
    setName(user.full_name?.trim() ?? "");
  }
  const [saveBusy, setSaveBusy] = useState(false);
  const [saveError, setSaveError] = useState("");
  const [saved, setSaved] = useState(false);
  const [summary, setSummary] = useState<OrderSummary | null>(null);
  const [points, setPoints] = useState<number | null>(null);
  const [loyalty, setLoyalty] = useState<LoyaltyAccount | null>(null);
  const [ordersError, setOrdersError] = useState(false);
  const [pointsError, setPointsError] = useState(false);
  const [summaryBusy, setSummaryBusy] = useState(false);
  const buttonRef = useRef<HTMLButtonElement | null>(null);
  const sheetRef = useRef<HTMLDivElement | null>(null);

  const displayName = user.full_name?.trim() || user.phone_e164 || text.account;

  const loadSummary = useCallback(async () => {
    setSummaryBusy(true);
    setOrdersError(false);
    setPointsError(false);
    const [orders, loyalty] = await Promise.allSettled([
      fetchAllOrders(),
      fetchLoyaltyAccount(),
    ]);
    if (orders.status === "fulfilled") {
      setSummary(summarizeOrders(orders.value));
    } else {
      setSummary(null);
      setOrdersError(true);
    }
    if (loyalty.status === "fulfilled") {
      setPoints(loyalty.value.points_balance);
      setLoyalty(loyalty.value);
    } else {
      setPoints(null);
      setLoyalty(null);
      setPointsError(true);
    }
    setSummaryBusy(false);
  }, []);

  useEffect(() => {
    if (!open) return;
    sheetRef.current?.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        setOpen(false);
        setSaved(false);
        setSaveError("");
        buttonRef.current?.focus();
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [open]);

  const close = () => {
    setOpen(false);
    setSaved(false);
    setSaveError("");
    buttonRef.current?.focus();
  };

  const save = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (saveBusy) return;
    const value = name.trim();
    if (!value) {
      setSaveError(text.nameRequired);
      return;
    }
    setSaveBusy(true);
    setSaveError("");
    setSaved(false);
    try {
      const updated = await updateMyProfile(value);
      onProfileUpdated(updated);
      setSaved(true);
    } catch {
      setSaveError(text.saveError);
    } finally {
      setSaveBusy(false);
    }
  };

  return (
    <div className="acct-wrap">
      <span className="acct-name" title={displayName}>
        {displayName}
      </span>
      <button
        type="button"
        ref={buttonRef}
        className="acct-button"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label={`${text.account}: ${displayName}`}
        onClick={() => {
          setOpen(true);
          void loadSummary();
        }}
      >
        <span className="acct-avatar" aria-hidden="true">
          <User size={18} />
        </span>
      </button>

      {open
        ? createPortal(
            <div className="acct-backdrop" role="presentation" onClick={close}>
              <div
                className="acct-sheet"
                role="dialog"
                aria-modal="true"
                aria-labelledby="account-panel-title"
                ref={sheetRef}
                tabIndex={-1}
                onClick={(event) => event.stopPropagation()}
              >
            <div className="acct-sheetHead">
              <div>
                <p className="acct-sheetEyebrow">
                  <Sparkles size={12} aria-hidden="true" /> SOFRA
                </p>
                <h2 id="account-panel-title" className="acct-sheetTitle">
                  {text.panelTitle}
                </h2>
              </div>
              <button type="button" className="acct-close" onClick={close} aria-label={text.close}>
                <X size={15} aria-hidden="true" />
              </button>
            </div>

            <div className="acct-identity">
              <span className="acct-identityAvatar" aria-hidden="true">
                <User size={20} />
              </span>
              <span className="acct-identityText">
                <span className="acct-identityName">{displayName}</span>
                <span className="acct-identityMeta" dir="ltr">
                  {user.phone_e164 ?? text.unverified}
                </span>
              </span>
            </div>

            <h3 className="acct-summaryTitle">{text.profileTitle}</h3>
            <form className="acct-form" onSubmit={save} noValidate>
              <label className="acct-label" htmlFor="account-name">
                {text.name}
                <input
                  id="account-name"
                  className="acct-input"
                  value={name}
                  onChange={(event) => {
                    setName(event.target.value);
                    setSaved(false);
                  }}
                  placeholder={text.namePlaceholder}
                  maxLength={MAX_NAME}
                  autoComplete="name"
                  aria-invalid={saveError ? true : undefined}
                />
              </label>
              <div className="acct-readonly">
                <span>
                  <Phone size={13} aria-hidden="true" /> {text.phone}
                </span>
                <span className="acct-readonlyValue">{user.phone_e164 ?? text.notRegistered}</span>
              </div>
              <div className="acct-readonly">
                <span>
                  <Mail size={13} aria-hidden="true" /> {text.email}
                </span>
                <span className="acct-readonlyValue" dir="auto">
                  {user.email ?? text.notRegistered}
                </span>
              </div>
              {saveError ? (
                <p className="acct-message acct-messageError" role="alert">
                  {saveError}
                </p>
              ) : saved ? (
                <p className="acct-message acct-messageOk" role="status">
                  {text.saved}
                </p>
              ) : null}
              <div className="acct-actions">
                <Button type="submit" loading={saveBusy} disabled={name.trim() === (user.full_name?.trim() ?? "")}>
                  {saveBusy ? text.saving : text.save}
                </Button>
              </div>
            </form>

            <div className="acct-summary">
              <div className="acct-summaryHead">
                <h3 className="acct-summaryTitle">{text.summaryTitle}</h3>
              </div>
              {summaryBusy && !summary ? (
                <p className="acct-loading">{text.summaryLoading}</p>
              ) : (
                <div className="acct-stats">
                  <Stat label={text.total} value={summary ? formatInteger(summary.total) : "—"} />
                  <Stat
                    label={text.successful}
                    value={summary ? formatInteger(summary.successful) : "—"}
                    tone="success"
                  />
                  <Stat
                    label={text.failed}
                    value={summary ? formatInteger(summary.failed) : "—"}
                    tone="failed"
                  />
                  <Stat
                    label={text.points}
                    value={points === null ? "—" : formatInteger(points)}
                    tone="points"
                  />
                </div>
              )}
              {ordersError ? (
                <p className="acct-message acct-messageError" role="alert">
                  {text.ordersError}
                </p>
              ) : null}
              {pointsError ? (
                <p className="acct-message acct-messageError" role="alert">
                  {text.pointsError}
                </p>
              ) : null}
              {ordersError || pointsError ? (
                <div className="acct-actions">
                  <Button variant="secondary" size="sm" onClick={() => void loadSummary()}>
                    {text.retry}
                  </Button>
                </div>
              ) : null}
              {loyalty ? (
                <div className="acct-loyalty" aria-label={text.loyaltyRules}>
                  <p className="acct-loyaltyTitle">{text.loyaltyRules}</p>
                  <div className="acct-loyaltyGrid">
                    <div className="acct-readonly"><span>{text.tier}</span><span className="acct-readonlyValue" dir="auto">{loyalty.tier?.name ?? text.noTier}</span></div>
                    <div className="acct-readonly"><span>{text.minRedeem}</span><span className="acct-readonlyValue" dir="ltr">{formatInteger(loyalty.min_redeem_points)}</span></div>
                    <div className="acct-readonly"><span>{text.expiry}</span><span className="acct-readonlyValue" dir="ltr">{formatInteger(loyalty.points_expiry_days)} {text.days}</span></div>
                    <div className="acct-readonly"><span>{text.pointValue}</span><span className="acct-readonlyValue" dir="ltr">{loyalty.redemption_value_per_point} JOD</span></div>
                  </div>
                </div>
              ) : null}
              <p className="acct-rule">{text.summaryRule}</p>
              <p className="acct-summaryNote">{text.summaryNote}</p>
            </div>

            <button type="button" className="acct-logout" onClick={onLogout}>
              <LogOut size={14} aria-hidden="true" /> {text.logout}
            </button>
              </div>
            </div>,
            document.body,
          )
        : null}
    </div>
  );
}
