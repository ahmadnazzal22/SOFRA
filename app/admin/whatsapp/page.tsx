"use client";

import { useCallback, useEffect, useState } from "react";
import Image from "next/image";
import styles from "./page.module.css";

type BridgeEvent = {
  id: string;
  type: string;
  status: string;
  at: string;
  details?: { messageType?: string; eventId?: string; reasonCode?: number };
};
type BridgeStatus = {
  status: string;
  session: string;
  connectedAt: string | null;
  lastConnectionAt: string | null;
  lastDisconnectCode: number | null;
  inboundCount: number;
  receiveEnabled: boolean;
  sendEnabled: false;
  webhookConfigured: boolean;
  recentEvents: BridgeEvent[];
};

async function api(path: string, method = "GET", body?: unknown) {
  const response = await fetch(`/api/console/admin/whatsapp-bridge/${path}`, {
    method,
    cache: "no-store",
    headers: body === undefined ? {} : { "content-type": "application/json" },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(payload.detail || "تعذر تنفيذ العملية.");
  return payload;
}

function formatDate(value: string | null) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString("ar-JO");
}

export default function WhatsAppAdminPage() {
  const [status, setStatus] = useState<BridgeStatus | null>(null);
  const [qr, setQr] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const refresh = useCallback(async () => {
    try {
      const next = await api("status") as BridgeStatus;
      setStatus(next);
      if (next.status === "qr") {
        const qrResult = await api("qr");
        setQr(typeof qrResult.qrDataUrl === "string" ? qrResult.qrDataUrl : null);
      } else {
        setQr(null);
      }
      setError("");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "تعذر تحميل حالة WhatsApp.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const initial = window.setTimeout(() => void refresh(), 0);
    const timer = window.setInterval(() => void refresh(), 5000);
    return () => {
      window.clearTimeout(initial);
      window.clearInterval(timer);
    };
  }, [refresh]);

  const action = async (path: string, body?: unknown, success = "تم تحديث الحالة.") => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api(path, "POST", body);
      setNotice(success);
      await refresh();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "تعذر تنفيذ العملية.");
    } finally {
      setBusy(false);
    }
  };

  const receiveChange = (enabled: boolean) =>
    void action("settings", { receiveEnabled: enabled }, enabled ? "تم تفعيل استقبال الرسائل." : "تم إيقاف استقبال الرسائل.");

  const logout = () => {
    if (window.confirm("سيتم فصل الجهاز وحذف جلسة الربط المحلية. هل تريد المتابعة؟")) {
      void action("logout", { confirm: true }, "تم فصل الحساب وحذف الجلسة المحلية.");
    }
  };

  const online = status?.status === "connected";

  return (
    <main className={styles.page} dir="rtl">
      <header className={styles.header}>
        <div>
          <p className={styles.eyebrow}>SOFRA · ADMIN</p>
          <h1>إدارة WhatsApp</h1>
          <p>إدارة الاتصال والاستقبال ومراقبة الأحداث الواردة.</p>
        </div>
        <span className={`${styles.status} ${online ? styles.online : styles.offline}`}>
          <i />{online ? "Online" : status?.status === "qr" ? "بانتظار QR" : status?.status === "reconnecting" ? "Reconnecting" : "Offline"}
        </span>
      </header>

      {error && <div className={styles.error} role="alert">{error}</div>}
      {notice && <div className={styles.notice} role="status">{notice}</div>}

      <section className={styles.grid}>
        <article className={styles.card}>
          <h2>حالة الاتصال</h2>
          <strong className={styles.big}>{loading ? "…" : status?.status ?? "غير متاح"}</strong>
          <dl>
            <div><dt>حالة الجلسة</dt><dd>{status?.session ?? "—"}</dd></div>
            <div><dt>آخر اتصال</dt><dd>{formatDate(status?.lastConnectionAt ?? null)}</dd></div>
            <div><dt>الرسائل الواردة</dt><dd>{status?.inboundCount ?? 0}</dd></div>
            <div><dt>Webhook</dt><dd>{status?.webhookConfigured ? "Configured" : "غير مهيأ"}</dd></div>
          </dl>
          <div className={styles.actions}>
            <button disabled={busy || loading || online} onClick={() => void action("connect", undefined, "بدأ الاتصال. امسح QR إذا ظهر.")}>اتصال / إعادة ربط</button>
            <button className={styles.secondary} disabled={busy || !online} onClick={() => void action("disconnect", undefined, "تم قطع الاتصال دون حذف الجلسة.")}>فصل مؤقت</button>
            <button className={styles.danger} disabled={busy || status?.session !== "present"} onClick={logout}>إلغاء الربط وحذف الجلسة</button>
          </div>
        </article>

        <article className={styles.card}>
          <h2>ربط الحساب عبر QR</h2>
          {qr ? (
            <div className={styles.qrWrap}>
              <Image src={qr} alt="WhatsApp pairing QR code" width={220} height={220} unoptimized />
              <p>افتح WhatsApp على الجهاز المملوك للحساب، ثم Linked Devices وامسح الرمز.</p>
            </div>
          ) : (
            <div className={styles.qrEmpty}>
              <span>QR</span>
              <p>{status?.status === "connected" ? "الحساب متصل." : "اضغط اتصال / إعادة ربط لإظهار رمز الربط."}</p>
            </div>
          )}
          <p className={styles.warning}>رمز QR وسيلة دخول حساسة. لا تشاركه أو تعرضه لغير مالك الحساب.</p>
        </article>

        <article className={styles.card}>
          <h2>إعدادات القنوات</h2>
          <label className={styles.toggleRow}>
            <span><b>استقبال الرسائل</b><small>السماح بتحويل الرسائل الواردة إلى Backend.</small></span>
            <input type="checkbox" checked={status?.receiveEnabled ?? false} disabled={busy || !status} onChange={(event) => receiveChange(event.target.checked)} />
          </label>
          <label className={styles.toggleRow}>
            <span><b>إرسال الرسائل</b><small>معطل افتراضياً ولا يوجد مسار إرسال في هذه النسخة.</small></span>
            <input type="checkbox" checked={false} disabled />
          </label>
          <p className={styles.warning}>لا توجد ردود تلقائية أو رسائل جماعية. لن يُرسل أي شيء من هذه اللوحة.</p>
        </article>
      </section>

      <section className={styles.card}>
        <div className={styles.logHeader}>
          <div><h2>سجل الأحداث</h2><p>بيانات تشغيلية فقط؛ لا يتم عرض نصوص الرسائل.</p></div>
          <button className={styles.secondary} disabled={loading} onClick={() => void refresh()}>تحديث</button>
        </div>
        <div className={styles.tableWrap}>
          <table>
            <thead><tr><th>الحدث</th><th>الحالة</th><th>النوع</th><th>الوقت</th></tr></thead>
            <tbody>
              {(status?.recentEvents ?? []).map((event) => (
                <tr key={event.id}>
                  <td dir="ltr">{event.type}</td>
                  <td>{event.status}</td>
                  <td>{event.details?.messageType ?? "—"}</td>
                  <td>{formatDate(event.at)}</td>
                </tr>
              ))}
              {!loading && (status?.recentEvents.length ?? 0) === 0 && <tr><td colSpan={4} className={styles.empty}>لا توجد أحداث بعد.</td></tr>}
            </tbody>
          </table>
        </div>
      </section>
    </main>
  );
}
