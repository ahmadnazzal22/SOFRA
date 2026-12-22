"use client";

import { Check, ClipboardList, Clock3, ShieldCheck, Users } from "lucide-react";
import { useState } from "react";
import styles from "./admin-console.module.css";

export type Page<T> = { items: T[]; total: number; offset: number; limit: number };

export type AdminUserItem = {
  id: string;
  phone_e164: string;
  status: string;
  global_role: string | null;
  phone_verified_at: string | null;
  created_at: string;
  username?: string | null;
  full_name?: string | null;
  email?: string | null;
};

export type AdminMembership = {
  kind: "store" | "brand";
  id: string;
  status: string;
  created_at: string;
  user_id: string;
  store_id?: string;
  store_name?: string | null;
  store_role_key?: string;
  store_role_name?: string;
  brand_id?: string;
  brand_name?: string;
  role_key?: string;
  branch_ids?: string[];
};

export type AdminUserDetail = AdminUserItem & { memberships: AdminMembership[] };

export type AdminOrderItem = {
  id: string;
  store_id: string;
  branch_id: string;
  customer_id: string;
  status: string;
  total: string;
  currency: string;
  created_at: string;
  customer_phone: string;
  branch_name: string;
  store_name: string;
};

export type AdminOrderEvent = {
  id: string;
  actor_user_id: string;
  actor_type: string;
  event_type: string;
  previous_status: string | null;
  new_status: string;
  reason: string | null;
  created_at: string;
  actor_name?: string | null;
  actor_phone?: string | null;
  actor_label?: string | null;
};

export type AdminOrderDetail = AdminOrderItem & {
  payment_status?: string;
  subtotal?: string;
  delivery_fee?: string;
  discount_total?: string;
  delivery_address?: string;
  cancel_request_status?: string | null;
  cancel_request_reason?: string | null;
  items: Array<{
    item_id: string;
    item_name: string;
    quantity: number;
    unit_price: string;
    line_total: string;
    discount_amount?: string;
    currency: string;
  }>;
  events: AdminOrderEvent[];
};

export type Permission = {
  id: string;
  key: string;
  description: string | null;
  is_active: boolean;
};

export type RbacRole = {
  id: string;
  store_id: string;
  key: string;
  name: string;
  is_active: boolean;
  permission_keys?: string[];
};

export type BrandMembership = {
  id: string;
  brand_id: string;
  user_id: string;
  role_key: string;
  status: string;
  branch_ids: string[];
  created_at: string;
};

export type HourException = {
  id: string;
  branch_id: string;
  exception_date: string;
  is_closed: boolean;
  opens_at: string | null;
  closes_at: string | null;
  reason: string | null;
};

/** The backend owns transitions; these are only the buttons we may offer. */
const NEXT_STATUS: Record<string, string[]> = {
  pending: ["accepted", "rejected"],
  accepted: ["preparing"],
  preparing: ["ready"],
  ready: ["out_for_delivery"],
  out_for_delivery: ["delivered"],
  delivered: [],
  rejected: [],
  cancelled: [],
};

const ORDER_STATUSES = [
  "pending",
  "accepted",
  "preparing",
  "ready",
  "out_for_delivery",
  "delivered",
  "rejected",
  "cancelled",
];

const STATUS_LABELS: Record<string, string> = {
  pending: "بانتظار قبول المطعم",
  accepted: "مقبول",
  preparing: "قيد التحضير",
  ready: "جاهز",
  out_for_delivery: "في الطريق",
  delivered: "تم التسليم",
  rejected: "مرفوض",
  cancelled: "ملغى",
  active: "نشط",
  suspended: "موقوف",
  disabled: "معطّل",
  revoked: "ملغى",
};

function label(status: string) {
  return STATUS_LABELS[status] ?? status;
}

function date(value: string | null | undefined) {
  if (!value) return "—";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? "—" : parsed.toLocaleString("ar-JO");
}

function money(value: string, currency: string) {
  const amount = Number(value);
  return `${Number.isFinite(amount) ? amount.toFixed(2) : value} ${currency}`;
}

function actorLabel(event: AdminOrderEvent) {
  return (
    event.actor_label ||
    event.actor_name ||
    event.actor_phone ||
    event.actor_user_id
  );
}

function Pager({
  offset,
  limit,
  total,
  onPage,
}: {
  offset: number;
  limit: number;
  total: number;
  onPage: (offset: number) => void;
}) {
  return (
    <div className={styles.filterBar}>
      <span className={styles.countBadge}>{total} نتيجة</span>
      <button
        className={styles.smallAction}
        type="button"
        disabled={offset === 0}
        onClick={() => onPage(Math.max(0, offset - limit))}
      >
        السابق
      </button>
      <span>{total === 0 ? "0" : offset + 1}–{Math.min(offset + limit, total)}</span>
      <button
        className={styles.smallAction}
        type="button"
        disabled={offset + limit >= total}
        onClick={() => onPage(offset + limit)}
      >
        التالي
      </button>
    </div>
  );
}

export function AdminUsersSection({
  page,
  loading,
  search,
  status,
  selected,
  onSearch,
  onStatus,
  onPage,
  onSelect,
  onStatusChange,
  onCreate,
  onEdit,
  onResetPassword,
  busy,
}: {
  page: Page<AdminUserItem> | null;
  loading: boolean;
  search: string;
  status: string;
  selected: AdminUserDetail | null;
  onSearch: (search: string) => void;
  onStatus: (status: string) => void;
  onPage: (offset: number) => void;
  onSelect: (user: AdminUserItem) => void;
  onStatusChange: (user: AdminUserItem, status: string) => void;
  onCreate: (payload: {full_name:string; username:string; password:string; phone:string; email?:string; global_role_key:"courier"|"staff"|"admin"; status:"active"|"suspended"|"disabled"}) => void;
  onEdit: (userId: string, payload: {full_name?:string; username?:string; phone?:string; email?:string; global_role_key?:string; status?:string}) => void;
  onResetPassword: (userId: string, password: string) => void;
  busy: boolean;
}) {
  const visible = (page?.items ?? []).filter(
    (user) => status === "" || user.status === status,
  );
  const [createError, setCreateError] = useState("");
  const [resetError, setResetError] = useState("");

  return (
    <div className={styles.managementLayout}>
      <section className={styles.panel}>
        <div className={styles.panelHeader}>
          <div><span className={styles.panelEyebrow}>إدارة الحسابات</span><h2>المستخدمون</h2></div>
          {page ? <span className={styles.countBadge}>{page.total} حساب</span> : null}
        </div>
        <form
          className={styles.inlineForm}
          onSubmit={(event) => {
            event.preventDefault();
            onSearch(new FormData(event.currentTarget).get("search")?.toString() ?? "");
          }}
        >
          <input name="search" defaultValue={search} placeholder="ابحث بالهاتف أو اسم المستخدم أو المعرف" maxLength={100} />
          <button className={styles.iconButton} type="submit" disabled={busy} aria-label="بحث"><ClipboardList size={19} /></button>
        </form>
        <label className={styles.selectLabel}>تصفية النتائج المعروضة
          <select value={status} onChange={(event) => onStatus(event.target.value)}>
            <option value="">كل الحالات</option>
            {["active", "suspended", "disabled", "pending"].map((value) => (
              <option key={value} value={value}>{label(value)}</option>
            ))}
          </select>
        </label>
        {page ? <Pager offset={page.offset} limit={page.limit} total={page.total} onPage={onPage} /> : null}
        <div className={styles.listStack}>
          {loading && !page ? <div className={styles.emptyState}><Users size={24} /><strong>جارٍ تحميل الحسابات…</strong></div> : null}
          {page && visible.length === 0 ? (
            <div className={styles.emptyState}><Users size={24} /><strong>لا توجد حسابات مطابقة</strong><span>جرّب عبارة بحث أخرى أو أزل التصفية.</span></div>
          ) : null}
          {visible.map((user) => (
            <article
              key={user.id}
              className={`${styles.brandCard} ${selected?.id === user.id ? styles.brandSelected : ""}`}
            >
              <button className={styles.brandSelect} onClick={() => onSelect(user)}>
                <span className={styles.logoTile}><Users size={19} /></span>
                <span className={styles.cardText}>
                  <strong dir="ltr">{user.full_name || user.username || user.phone_e164}</strong>
                  <small dir="ltr">{user.username ? `@${user.username} · ` : ""}{user.phone_e164} · {user.global_role ?? "بدون دور عام"} · {date(user.created_at)}</small>
                </span>
                <span className={styles.statusPill}>{label(user.status)}</span>
              </button>
            </article>
          ))}
        </div>
        <div className={styles.divider} />
        <div className={styles.panelHeader}><div><span className={styles.panelEyebrow}>حساب جديد</span><h2>إنشاء موظف / مندوب</h2></div></div>
        <form className={styles.formStack} onSubmit={(event) => {
          event.preventDefault();
          setCreateError("");
          const fd = new FormData(event.currentTarget);
          const password = String(fd.get("password") ?? "");
          const confirm = String(fd.get("password_confirm") ?? "");
          if (password !== confirm) { setCreateError("كلمتا المرور غير متطابقتين."); return; }
          if (password.length < 12) { setCreateError("كلمة المرور يجب أن تكون 12 حرفاً على الأقل."); return; }
          const username = String(fd.get("username") ?? "").trim();
          if (!/^[A-Za-z0-9._-]{3,64}$/.test(username)) { setCreateError("اسم المستخدم يجب أن يكون 3-64 حرفاً (حروف/أرقام/._-)."); return; }
          onCreate({
            full_name: String(fd.get("full_name") ?? "").trim(),
            username,
            password,
            phone: String(fd.get("phone") ?? "").trim(),
            email: String(fd.get("email") ?? "").trim() || undefined,
            global_role_key: (String(fd.get("global_role_key") ?? "courier") as "courier"|"admin"),
            status: (String(fd.get("status") ?? "active") as "active"|"suspended"|"disabled"),
          });
          event.currentTarget.reset();
        }}>
          <div className={styles.formRow}>
            <label>الاسم الكامل<input name="full_name" required maxLength={120} /></label>
            <label>اسم المستخدم<input name="username" required maxLength={64} dir="ltr" placeholder="courier.zarqa1" /></label>
          </div>
          <div className={styles.formRow}>
            <label>رقم الهاتف<input name="phone" required maxLength={24} dir="ltr" placeholder="+9627..." /></label>
            <label>البريد الإلكتروني (اختياري)<input name="email" maxLength={320} dir="ltr" type="email" /></label>
          </div>
          <div className={styles.formRow}>
            <label>كلمة المرور<input name="password" required minLength={12} type="password" autoComplete="new-password" /></label>
            <label>تأكيد كلمة المرور<input name="password_confirm" required minLength={12} type="password" autoComplete="new-password" /></label>
          </div>
          <div className={styles.formRow}>
            <label>نوع الحساب
              <select name="global_role_key" defaultValue="courier">
                <option value="courier">مندوب</option>
                <option value="staff">موظف (صلاحيات محددة)</option>
                  <option value="admin">مدير (صلاحيات كاملة)</option>
              </select>
            </label>
            <label>حالة الحساب عند الإنشاء
              <select name="status" defaultValue="active">
                <option value="active">فعّال</option>
                <option value="suspended">معلّق</option>
                <option value="disabled">معطّل</option>
              </select>
            </label>
          </div>
          {createError ? <div className={styles.errorBanner} style={{position:"static"}}>{createError}</div> : null}
          <button className={styles.primaryButton} type="submit" disabled={busy}>إنشاء الحساب</button>
          <small className={styles.cardText}>كلمة المرور تُحفظ مشفرة ولا تظهر بعد الحفظ. حساب المندوب يسجّل الدخول من تطبيق المندوب باسم المستخدم وكلمة المرور.</small>
        </form>
      </section>

      <section className={styles.panel}>
        <div className={styles.panelHeader}>
          <div><span className={styles.panelEyebrow}>تفاصيل الحساب</span><h2>{selected ? (selected.full_name || selected.username || selected.phone_e164) : "اختر حساباً"}</h2></div>
        </div>
        {!selected ? (
          <div className={styles.emptyState}><Users size={24} /><strong>اختر حساباً من القائمة</strong><span>تظهر العضويات وحالة الحساب هنا.</span></div>
        ) : (
          <>
            <div className={styles.detailGrid}>
              <span>الاسم: {selected.full_name ?? "—"}</span>
              <span dir="ltr">اسم المستخدم: {selected.username ?? "—"}</span>
              <span dir="ltr">الهاتف: {selected.phone_e164}</span>
              <span>الحالة: {label(selected.status)}</span>
              <span>الدور العام: {selected.global_role ?? "—"}</span>
              <span>الهاتف مؤكد: {selected.phone_verified_at ? date(selected.phone_verified_at) : "لا"}</span>
              <span>تاريخ الإنشاء: {date(selected.created_at)}</span>
            </div>
            <div className={styles.divider} />
            <div className={styles.panelHeader}><div><span className={styles.panelEyebrow}>حالة الحساب</span><h2>تغيير الحالة</h2></div></div>
            <div className={styles.cardActions}>
              {["active", "suspended", "disabled"].filter((value) => value !== selected.status).map((value) => (
                <button key={value} className={styles.smallAction} disabled={busy} onClick={() => {
                  if (value !== "active" && !window.confirm(`هل تريد تغيير حالة الحساب إلى "${label(value)}"؟`)) return;
                  onStatusChange(selected, value);
                }}>
                  {label(value)}
                </button>
              ))}
            </div>
            <div className={styles.divider} />
            <div className={styles.panelHeader}><div><span className={styles.panelEyebrow}>تعديل الحساب</span><h2>تعديل البيانات</h2></div></div>
            <form className={styles.formStack} key={selected.id} onSubmit={(event) => {
              event.preventDefault();
              const fd = new FormData(event.currentTarget);
              const uname = String(fd.get("username") ?? "").trim();
              if (uname && !/^[A-Za-z0-9._-]{3,64}$/.test(uname)) { setResetError("اسم المستخدم يجب أن يكون 3-64 حرفاً (حروف/أرقام/._-)."); return; }
              onEdit(selected.id, {
                full_name: String(fd.get("full_name") ?? "").trim() || undefined,
                username: uname || undefined,
                phone: String(fd.get("phone") ?? "").trim() || undefined,
                email: String(fd.get("email") ?? "").trim() || undefined,
                global_role_key: String(fd.get("global_role_key") ?? ""),
                status: String(fd.get("status") ?? ""),
              });
            }}>
              <div className={styles.formRow}>
                <label>الاسم الكامل<input name="full_name" defaultValue={selected.full_name ?? ""} maxLength={120} /></label>
                <label>اسم المستخدم<input name="username" defaultValue={selected.username ?? ""} maxLength={64} dir="ltr" /></label>
              </div>
              <div className={styles.formRow}>
                <label>رقم الهاتف<input name="phone" defaultValue={selected.phone_e164} maxLength={24} dir="ltr" /></label>
                <label>البريد الإلكتروني<input name="email" defaultValue={selected.email ?? ""} maxLength={320} dir="ltr" type="email" /></label>
              </div>
              <div className={styles.formRow}>
                <label>نوع الحساب
                  <select name="global_role_key" defaultValue={selected.global_role ?? "courier"}>
                    <option value="courier">مندوب</option>
                    <option value="staff">موظف (صلاحيات محددة)</option>
                  <option value="admin">مدير (صلاحيات كاملة)</option>
                    <option value="customer">عميل</option>
                  </select>
                </label>
                <label>حالة الحساب
                  <select name="status" defaultValue={selected.status}>
                    <option value="active">فعّال</option>
                    <option value="suspended">معلّق</option>
                    <option value="disabled">معطّل</option>
                  </select>
                </label>
              </div>
              <button className={styles.secondaryButton} type="submit" disabled={busy}>حفظ التعديل</button>
            </form>
            <div className={styles.divider} />
            <div className={styles.panelHeader}><div><span className={styles.panelEyebrow}>كلمة المرور</span><h2>إعادة تعيين</h2></div></div>
            <form className={styles.formStack} onSubmit={(event) => {
              event.preventDefault();
              setResetError("");
              const fd = new FormData(event.currentTarget);
              const p1 = String(fd.get("password") ?? "");
              const p2 = String(fd.get("password_confirm") ?? "");
              if (p1 !== p2) { setResetError("كلمتا المرور غير متطابقتين."); return; }
              if (p1.length < 12) { setResetError("كلمة المرور يجب أن تكون 12 حرفاً على الأقل."); return; }
              if (!window.confirm("سيتم تغيير كلمة المرور وإنهاء الجلسات الحالية. هل تريد المتابعة؟")) return;
              onResetPassword(selected.id, p1);
              event.currentTarget.reset();
            }}>
              <div className={styles.formRow}>
                <label>كلمة مرور جديدة<input name="password" type="password" minLength={12} required autoComplete="new-password" /></label>
                <label>تأكيد كلمة المرور<input name="password_confirm" type="password" minLength={12} required autoComplete="new-password" /></label>
              </div>
              {resetError ? <div className={styles.errorBanner} style={{position:"static"}}>{resetError}</div> : null}
              <button className={styles.secondaryButton} type="submit" disabled={busy}>إعادة تعيين كلمة المرور</button>
            </form>
            <div className={styles.divider} />
            <div className={styles.panelHeader}><div><span className={styles.panelEyebrow}>العضويات</span><h2>النطاقات</h2></div></div>
            <div className={styles.catalogList}>
              {selected.memberships.map((membership) => (
                <article className={styles.categoryCard} key={`${membership.kind}-${membership.id}`}>
                  <div className={styles.categoryHeading}>
                    <div>
                      <h3>{membership.kind === "store" ? membership.store_name ?? "متجر" : membership.brand_name ?? "علامة"}</h3>
                      <span>{membership.kind === "store" ? membership.store_role_name : membership.role_key} · {label(membership.status)}</span>
                    </div>
                  </div>
                  {membership.kind === "brand" && membership.branch_ids && membership.branch_ids.length > 0 ? (
                    <small className={styles.cardText}>الفروع: {membership.branch_ids.join("، ")}</small>
                  ) : null}
                </article>
              ))}
              {selected.memberships.length === 0 ? (
                <div className={styles.emptyState}><ShieldCheck size={22} /><strong>لا توجد عضويات</strong></div>
              ) : null}
            </div>
          </>
        )}
      </section>
    </div>
  );
}

export function AdminOrdersSection({
  page,
  loading,
  search,
  status,
  storeId,
  stores,
  selected,
  onSearch,
  onStatus,
  onStore,
  onPage,
  onSelect,
  onStatusChange,
  onDispatch,
  busy,
}: {
  page: Page<AdminOrderItem> | null;
  loading: boolean;
  search: string;
  status: string;
  storeId: string;
  stores: Array<{ id: string; name: string }>;
  selected: AdminOrderDetail | null;
  onSearch: (search: string) => void;
  onStatus: (status: string) => void;
  onStore: (storeId: string) => void;
  onPage: (offset: number) => void;
  onSelect: (orderId: string) => void;
  onStatusChange: (orderId: string, status: string, reason: string) => void;
  onDispatch?: (orderId: string) => void;
  busy: boolean;
}) {
  const [reason, setReason] = useState("");
  const next = selected ? NEXT_STATUS[selected.status] ?? [] : [];

  return (
    <div className={styles.managementLayout}>
      <section className={styles.panel}>
        <div className={styles.panelHeader}>
          <div><span className={styles.panelEyebrow}>إدارة الطلبات</span><h2>الطلبات</h2></div>
          {page ? <span className={styles.countBadge}>{page.total} طلب</span> : null}
        </div>
        <form
          className={styles.formStack}
          onSubmit={(event) => {
            event.preventDefault();
            onSearch(new FormData(event.currentTarget).get("search")?.toString() ?? "");
          }}
        >
          <label>بحث في الطلبات
            <input name="search" defaultValue={search} placeholder="معرّف الطلب، هاتف العميل، الفرع أو المتجر" maxLength={100} />
          </label>
          <div className={styles.formRow}>
            <label>الحالة
              <select value={status} onChange={(event) => onStatus(event.target.value)}>
                <option value="">كل الحالات</option>
                {ORDER_STATUSES.map((value) => <option key={value} value={value}>{label(value)}</option>)}
              </select>
            </label>
            <label>المتجر
              <select value={storeId} onChange={(event) => onStore(event.target.value)}>
                <option value="">كل المتاجر</option>
                {stores.map((store) => <option key={store.id} value={store.id}>{store.name}</option>)}
              </select>
            </label>
          </div>
          <button className={styles.secondaryButton} type="submit" disabled={busy}><ClipboardList size={16} /> تطبيق البحث</button>
        </form>
        {page ? <Pager offset={page.offset} limit={page.limit} total={page.total} onPage={onPage} /> : null}
        <div className={styles.listStack}>
          {loading && !page ? <div className={styles.emptyState}><ClipboardList size={24} /><strong>جارٍ تحميل الطلبات…</strong></div> : null}
          {page && page.items.length === 0 ? (
            <div className={styles.emptyState}><ClipboardList size={24} /><strong>لا توجد طلبات مطابقة</strong></div>
          ) : null}
          {(page?.items ?? []).map((order) => (
            <article
              key={order.id}
              className={`${styles.brandCard} ${selected?.id === order.id ? styles.brandSelected : ""}`}
            >
              <button className={styles.brandSelect} onClick={() => onSelect(order.id)}>
                <span className={styles.logoTile}><ClipboardList size={19} /></span>
                <span className={styles.cardText}>
                  <strong dir="ltr">{order.id.slice(0, 8)}</strong>
                  <small>{order.store_name} · {order.branch_name} · {date(order.created_at)}</small>
                </span>
                <span>{money(order.total, order.currency)}</span>
                <span className={styles.statusPill}>{label(order.status)}</span>
              </button>
            </article>
          ))}
        </div>
      </section>

      <section className={styles.panel}>
        <div className={styles.panelHeader}>
          <div><span className={styles.panelEyebrow}>تفاصيل الطلب</span><h2>{selected ? selected.id.slice(0, 8) : "اختر طلباً"}</h2></div>
        </div>
        {!selected ? (
          <div className={styles.emptyState}><ClipboardList size={24} /><strong>اختر طلباً من القائمة</strong><span>تظهر الأصناف والأسعار وسجل الأحداث هنا.</span></div>
        ) : (
          <>
            <div className={styles.detailGrid}>
              <span>الحالة: {label(selected.status)}</span>
              <span>الإجمالي: {money(selected.total, selected.currency)}</span>
              <span>العميل: <bdi dir="ltr">{selected.customer_phone}</bdi></span>
              <span>طلب إلغاء: {selected.cancel_request_status ?? "لا"}</span>
            </div>
            <div className={styles.divider} />
            <div className={styles.panelHeader}><div><span className={styles.panelEyebrow}>الأصناف</span><h2>محتويات الطلب</h2></div></div>
            <div className={styles.catalogList}>
              {selected.items.map((item) => (
                <article className={styles.categoryCard} key={item.item_id}>
                  <div className={styles.categoryHeading}>
                    <div><h3>{item.item_name}</h3><span>{item.quantity} × {money(item.unit_price, item.currency)}</span></div>
                    <strong>{money(item.line_total, item.currency)}</strong>
                  </div>
                </article>
              ))}
            </div>
            <div className={styles.divider} />
            <div className={styles.panelHeader}><div><span className={styles.panelEyebrow}>الانتقالات المسموحة</span><h2>تحديث الحالة</h2></div></div>
            {next.length === 0 ? (
              <div className={styles.infoBanner}><Check size={16} /> لا توجد حالات تالية لهذا الطلب.</div>
            ) : (
              <form
                className={styles.formStack}
                onSubmit={(event) => {
                  event.preventDefault();
                  // FormData(form) does not include the submit button's
                  // name/value; read the clicked transition directly.
                  const chosen = (event.nativeEvent.submitter as HTMLButtonElement | null)?.value;
                  if (chosen) onStatusChange(selected.id, chosen, reason);
                }}
              >
                <label>السبب (اختياري)
                  <input value={reason} onChange={(event) => setReason(event.target.value)} maxLength={500} />
                </label>
                <div className={styles.cardActions}>
                  {next.map((value) => (
                    <button key={value} className={styles.smallAction} type="submit" name="next_status" value={value} disabled={busy}>
                      {label(value)}
                    </button>
                  ))}
                  {onDispatch && ["accepted", "preparing", "ready"].includes(selected.status) ? (
                    <button
                      className={styles.smallAction}
                      type="button"
                      disabled={busy}
                      onClick={() => onDispatch(selected.id)}
                    >
                      توزيع على مندوب
                    </button>
                  ) : null}
                </div>
              </form>
            )}
            <div className={styles.divider} />
            <div className={styles.panelHeader}><div><span className={styles.panelEyebrow}>سجل الأحداث</span><h2>التimeline</h2></div></div>
            <div className={styles.timeline}>
              {[...selected.events].reverse().map((event) => (
                <div className={styles.timelineRow} key={event.id}>
                  <span className={styles.timelineDot} />
                  <div>
                    <strong>{label(event.new_status)}</strong>
                    <small>{event.event_type} · {actorLabel(event)} · {date(event.created_at)}</small>
                    {event.reason ? <p>{event.reason}</p> : null}
                  </div>
                </div>
              ))}
              {selected.events.length === 0 ? (
                <div className={styles.emptyState}><Clock3 size={22} /><strong>لا توجد أحداث مسجلة</strong></div>
              ) : null}
            </div>
          </>
        )}
      </section>
    </div>
  );
}

export function RbacSection({
  stores,
  roles,
  permissions,
  selectedRoleId,
  selectedKeys,
  response,
  busy,
  onSelectStore,
  onSelectRole,
  onToggleKey,
  onSave,
}: {
  stores: Array<{ id: string; name: string }>;
  roles: RbacRole[];
  permissions: Permission[];
  selectedRoleId: string;
  selectedKeys: string[];
  response: string;
  busy: boolean;
  onSelectStore: (storeId: string) => void;
  onSelectRole: (roleId: string) => void;
  onToggleKey: (key: string) => void;
  onSave: () => void;
}) {
  return (
    <div className={styles.managementLayout}>
      <section className={styles.panel}>
        <div className={styles.panelHeader}>
          <div><span className={styles.panelEyebrow}>الصلاحيات</span><h2>أدوار المتاجر</h2></div>
          <span className={styles.countBadge}>{permissions.length} صلاحية</span>
        </div>
        <label className={styles.selectLabel}>المتجر
          <select defaultValue="" onChange={(event) => onSelectStore(event.target.value)}>
            <option value="">اختر المتجر</option>
            {stores.map((store) => <option key={store.id} value={store.id}>{store.name}</option>)}
          </select>
        </label>
        <label className={styles.selectLabel}>الدور
          <select value={selectedRoleId} onChange={(event) => onSelectRole(event.target.value)}>
            <option value="">اختر الدور</option>
            {roles.map((role) => <option key={role.id} value={role.id}>{role.name}</option>)}
          </select>
        </label>
        <div className={styles.infoBanner}><ShieldCheck size={16} /> الصلاحيات تُحفظ عبر واجهة الإدارة، والخادم هو المرجع النهائي للرفض أو القبول.</div>
      </section>

      <section className={styles.panel}>
        <div className={styles.panelHeader}><div><span className={styles.panelEyebrow}>مفاتيح الصلاحيات</span><h2>منح أو سحب</h2></div></div>
        <div className={styles.checkboxGrid}>
          {permissions.map((permission) => (
            <label key={permission.id} className={styles.permissionKey}>
              <input
                type="checkbox"
                checked={selectedKeys.includes(permission.key)}
                disabled={!permission.is_active || busy}
                onChange={() => onToggleKey(permission.key)}
              />
              <span dir="ltr">{permission.key}</span>
              {permission.description ? <small>{permission.description}</small> : null}
            </label>
          ))}
          {permissions.length === 0 ? (
            <div className={styles.emptyState}><ShieldCheck size={22} /><strong>لا توجد صلاحيات لعرضها</strong></div>
          ) : null}
        </div>
        {response ? <div className={styles.noticeBanner}><Check size={16} /> {response}</div> : null}
        <button className={styles.secondaryButton} type="button" disabled={busy || roles.length === 0} onClick={onSave}>
          <Check size={16} /> حفظ صلاحيات الدور
        </button>
      </section>
    </div>
  );
}

export function BrandMembershipsSection({
  brandName,
  branches,
  memberships,
  busy,
  onCreate,
  onUpdate,
}: {
  brandName: string | null;
  branches: Array<{ id: string; name: string }>;
  memberships: BrandMembership[];
  busy: boolean;
  onCreate: (userId: string, roleKey: string, branchIds: string[]) => void;
  onUpdate: (membership: BrandMembership, update: { role_key?: string; status?: string; branch_ids?: string[] }) => void;
}) {
  return (
    <div className={styles.managementLayout}>
      <section className={styles.panel}>
        <div className={styles.panelHeader}>
          <div><span className={styles.panelEyebrow}>{brandName ?? "اختر علامة"}</span><h2>عضويات العلامة</h2></div>
          <span className={styles.countBadge}>{memberships.length} عضوية</span>
        </div>
        <form
          className={styles.formStack}
          onSubmit={(event) => {
            event.preventDefault();
            const data = new FormData(event.currentTarget);
            onCreate(
              String(data.get("user_id") ?? "").trim(),
              String(data.get("role_key") ?? "manager"),
              data.getAll("branch_id").map(String),
            );
            event.currentTarget.reset();
          }}
        >
          <label>معرّف المستخدم
            <input name="user_id" required maxLength={64} dir="ltr" placeholder="UUID" />
          </label>
          <label>الدور
            <select name="role_key" defaultValue="manager">
              <option value="owner">owner</option>
              <option value="manager">manager</option>
            </select>
          </label>
          <label>نطاق الفروع</label>
          <div className={styles.checkboxGrid}>
            {branches.map((branch) => (
              <label key={branch.id} className={styles.permissionKey}>
                <input type="checkbox" name="branch_id" value={branch.id} />
                <span>{branch.name}</span>
              </label>
            ))}
          </div>
          <button className={styles.secondaryButton} type="submit" disabled={busy || !brandName}><Users size={16} /> منح العضوية</button>
        </form>
      </section>

      <section className={styles.panel}>
        <div className={styles.panelHeader}><div><span className={styles.panelEyebrow}>الأعضاء</span><h2>عضويات {brandName ?? "العلامة"}</h2></div></div>
        <div className={styles.catalogList}>
          {memberships.map((membership) => (
            <article className={styles.categoryCard} key={membership.id}>
              <div className={styles.categoryHeading}>
                <div><h3 dir="ltr">{membership.user_id}</h3><span>{membership.role_key} · {label(membership.status)}</span></div>
                <button
                  className={styles.smallAction}
                  disabled={busy}
                  onClick={() => onUpdate(membership, { status: membership.status === "active" ? "suspended" : "active" })}
                >
                  {membership.status === "active" ? "إيقاف" : "تفعيل"}
                </button>
              </div>
              <label className={styles.selectLabel}>الدور
                <select
                  value={membership.role_key}
                  disabled={busy}
                  onChange={(event) => onUpdate(membership, { role_key: event.target.value })}
                >
                  <option value="owner">owner</option>
                  <option value="manager">manager</option>
                </select>
              </label>
            </article>
          ))}
          {memberships.length === 0 ? (
            <div className={styles.emptyState}><Users size={24} /><strong>لا توجد عضويات</strong><span>امنح مستخدماً عضوية على هذه العلامة.</span></div>
          ) : null}
        </div>
      </section>
    </div>
  );
}

export function HourExceptionsSection({
  branches,
  selectedBranch,
  exceptions,
  busy,
  onSelectBranch,
  onCreate,
  onUpdate,
}: {
  branches: Array<{ id: string; name: string }>;
  selectedBranch: { id: string; name: string } | null;
  exceptions: HourException[];
  busy: boolean;
  onSelectBranch: (branchId: string) => void;
  onCreate: (body: Record<string, unknown>) => void;
  onUpdate: (exception: HourException, body: Record<string, unknown>) => void;
}) {
  return (
    <div className={styles.panel}>
      <div className={styles.panelHeader}>
        <div><span className={styles.panelEyebrow}>حالات خاصة</span><h2>استثناءات ساعات العمل</h2></div>
        <span className={styles.countBadge}>{exceptions.length} استثناء</span>
      </div>
      <label className={styles.selectLabel}>الفرع
        <select value={selectedBranch?.id ?? ""} onChange={(event) => onSelectBranch(event.target.value)}>
          <option value="">اختر الفرع</option>
          {branches.map((branch) => <option key={branch.id} value={branch.id}>{branch.name}</option>)}
        </select>
      </label>
      {selectedBranch ? (
        <form
          className={styles.formStack}
          onSubmit={(event) => {
            event.preventDefault();
            const data = new FormData(event.currentTarget);
            const closed = data.get("is_closed") === "on";
            onCreate({
              exception_date: String(data.get("exception_date") ?? ""),
              is_closed: closed,
              opens_at: closed ? null : String(data.get("opens_at") ?? "") || null,
              closes_at: closed ? null : String(data.get("closes_at") ?? "") || null,
              reason: String(data.get("reason") ?? "") || null,
            });
            event.currentTarget.reset();
          }}
        >
          <div className={styles.formRow}>
            <label>التاريخ<input name="exception_date" type="date" required /></label>
            <label className={styles.availabilityToggle}><input name="is_closed" type="checkbox" /> مغلق بالكامل</label>
          </div>
          <div className={styles.formRow}>
            <label>الفتح<input name="opens_at" type="time" /></label>
            <label>الإغلاق<input name="closes_at" type="time" /></label>
          </div>
          <label>السبب<input name="reason" maxLength={500} /></label>
          <button className={styles.secondaryButton} type="submit" disabled={busy}><Clock3 size={16} /> إضافة استثناء</button>
        </form>
      ) : null}
      <div className={styles.catalogList}>
        {exceptions.map((exception) => (
          <article className={styles.categoryCard} key={exception.id}>
            <div className={styles.categoryHeading}>
              <div>
                <h3>{date(exception.exception_date)}</h3>
                <span>{exception.is_closed ? "مغلق" : `${exception.opens_at ?? "—"} – ${exception.closes_at ?? "—"}`}</span>
              </div>
              <button
                className={styles.smallAction}
                disabled={busy}
                onClick={() => onUpdate(exception, { is_closed: !exception.is_closed })}
              >
                {exception.is_closed ? "فتح" : "إغلاق"}
              </button>
            </div>
            {exception.reason ? <p>{exception.reason}</p> : null}
          </article>
        ))}
        {exceptions.length === 0 ? (
          <div className={styles.emptyState}><Clock3 size={22} /><strong>لا توجد استثناءات</strong></div>
        ) : null}
      </div>
    </div>
  );
}
