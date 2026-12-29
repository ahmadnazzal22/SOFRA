"use client";

import {
  useCallback,
  useEffect,
  useMemo,
  useState,
} from "react";

import { LocaleProvider } from "@/app/components/locale-provider";
import { AuthProvider } from "@/app/components/auth-provider";
import { StoreProvider } from "@/app/components/store-provider";
import {
  Badge,
  Button,
  Card,
  CardBody,
  CardHead,
  EmptyState,
  ErrorState,
  Field,
  Input,
  Select,
  Spinner,
  Switch,
  Tabs,
  TabPanel,
  ActiveBadge,
  PermissionDenied,
  Alert,
  Modal,
  PageHead,
} from "@/app/components/ui";
import { usePermissions, PermissionGate } from "@/app/components/permission-gate";
import { useStore } from "@/app/components/store-provider";
import { useAuth } from "@/app/components/auth-provider";
import { useI18n, type Translate } from "@/app/components/locale-provider";
import {
  login,
  logout,
  listStores,
  listBranches,
  createBranch,
  getMenuCatalog,
  listMenus,
  listStoreOrders,
  updateOrderStatus,
  listStaff,
  setItemPrice,
} from "@/app/lib/partner";
import type {
  StoreOrder,
  Branch,
  Menu,
  MenuCatalog,
  StaffMember,
  BranchCreatePayload,
} from "@/app/lib/types";
import { PERMISSIONS } from "@/app/lib/permissions";
import { formatPrice, formatClock, formatDateTime, weekdayName } from "@/app/lib/format";

type View =
  | "dashboard"
  | "branches"
  | "menu"
  | "orders"
  | "staff"
  | "settings";

/* ------------------------------------------------------------------ toast */

type Toast = {
  id: string;
  title: string;
  description?: string;
  variant: "success" | "error" | "info";
};

function useToast() {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const toast = useCallback(
    (t: Omit<Toast, "id">) => {
      const id = Math.random().toString(36).slice(2);
      setToasts((prev) => [...prev, { ...t, id }]);
      setTimeout(
        () => setToasts((prev) => prev.filter((x) => x.id !== id)),
        5000,
      );
    },
    [],
  );
  const dismiss = useCallback((id: string) => {
    setToasts((prev) => prev.filter((x) => x.id !== id));
  }, []);
  return { toasts, toast, dismiss };
}

function ToastRegion({ toasts, dismiss }: { toasts: Toast[]; dismiss: (id: string) => void }) {
  const dir =
    typeof document !== "undefined" ? (document.documentElement.dir as "rtl" | "ltr") : "rtl";
  const side = dir === "rtl" ? "right" : "left";
  return (
    <div
      style={{
        position: "fixed",
        top: "var(--s-6)",
        [side]: "var(--s-5)",
        zIndex: 200,
        display: "flex",
        flexDirection: "column",
        gap: "var(--s-2)",
        width: "min(420px, calc(100vw - 32px))",
      }}
    >
      {toasts.map((t) => (
        <Toast key={t.id} toast={t} dismiss={dismiss} />
      ))}
    </div>
  );
}

function Toast({ toast, dismiss }: { toast: Toast; dismiss: (id: string) => void }) {
  const { t } = useI18n();
  const variants: Record<string, { bg: string; border: string; color: string }> = {
    success: { bg: "rgba(53, 214, 160, 0.12)", border: "rgba(53, 214, 160, 0.35)", color: "#1f6b45" },
    error: { bg: "rgba(255, 107, 107, 0.12)", border: "rgba(255, 92, 57, 0.35)", color: "#9c2f22" },
    info: { bg: "rgba(255, 92, 57, 0.12)", border: "rgba(255, 92, 57, 0.35)", color: "#d94120" },
  };
  const v = variants[toast.variant];
  const icon = toast.variant === "success" ? "✓" : toast.variant === "error" ? "✕" : "i";
  return (
    <div
      style={{
        display: "flex",
        alignItems: "flex-start",
        gap: "var(--s-3)",
        padding: "var(--s-3) var(--s-4)",
        borderRadius: "var(--r-md)",
        background: v.bg,
        border: "1px solid " + v.border,
        boxShadow: "var(--shadow-md)",
        color: v.color,
        fontSize: "0.92rem",
        animation: "sofra-rise 240ms cubic-bezier(0.22,1,0.36,1)",
      }}
    >
      <span
        style={{
          display: "grid",
          placeItems: "center",
          inlineSize: "20px",
          blockSize: "20px",
          borderRadius: "50%",
          background: "rgba(0,0,0,0.25)",
          color: "var(--ink)",
          fontWeight: 700,
          fontSize: "0.8rem",
          flex: "none",
        }}
      >
        {icon}
      </span>
      <div style={{ display: "flex", flexDirection: "column", gap: "2px" }}>
        <div style={{ fontWeight: 600 }}>{toast.title}</div>
        {toast.description && (
          <div style={{ fontSize: "0.85rem", opacity: 0.9 }}>{toast.description}</div>
        )}
      </div>
      <button
        type="button"
        onClick={() => dismiss(toast.id)}
        style={{
          background: "none",
          border: 0,
          color: "inherit",
          opacity: 0.6,
          cursor: "pointer",
          padding: "var(--s-1)",
          marginBlockStart: "2px",
          flex: "none",
        }}
        aria-label={t("common.close")}
      >
        ✕
      </button>
    </div>
  );
}

/* ------------------------------------------------------------------ helpers */

function statusPill(status: string) {
  const map: Record<string, { bg: string; color: string }> = {
    pending: { bg: "rgba(245, 184, 65, 0.14)", color: "#b57426" },
    accepted: { bg: "rgba(53, 214, 160, 0.13)", color: "#1fa87a" },
    preparing: { bg: "rgba(255, 92, 57, 0.14)", color: "#d94120" },
    ready: { bg: "rgba(53, 214, 160, 0.13)", color: "#1fa87a" },
    out_for_delivery: { bg: "rgba(53, 214, 160, 0.13)", color: "#1fa87a" },
    delivered: { bg: "rgba(53, 214, 160, 0.13)", color: "#1fa87a" },
    rejected: { bg: "rgba(255, 107, 107, 0.12)", color: "#9c2f22" },
    cancelled: { bg: "rgba(140, 47, 34, 0.12)", color: "#7f2419" },
  };
  const m = map[status] ?? { bg: "rgba(143, 161, 170, 0.12)", color: "#6b7a84" };
  return (
    <span
      style={{
        ...m,
        padding: "2px 8px",
        borderRadius: "var(--r-pill)",
        fontSize: "0.8rem",
        fontWeight: 600,
        display: "inline-flex",
        alignItems: "center",
        gap: "var(--s-1)",
      }}
    >
      <span
        style={{
          inlineSize: "7px",
          blockSize: "7px",
          borderRadius: "50%",
          background: "currentColor",
          flex: "none",
        }}
      />
      {status}
    </span>
  );
}

function money(value: string | null | undefined, currency: string): string {
  if (value === null || value === undefined) return "—";
  const n = Number(value);
  if (!Number.isFinite(n)) return "—";
  return n.toFixed(2) + " " + currency;
}

/* ------------------------------------------------------------------ page */

export default function RestaurantPage() {
  return (
    <LocaleProvider>
      <AuthProvider>
        <StoreProvider>
          <RestaurantPageBody />
        </StoreProvider>
      </AuthProvider>
    </LocaleProvider>
  );
}

function RestaurantPageBody() {
  const { t } = useI18n();
  const { status, signIn, signOut } = useAuth();
  const {
    stores,
    loading: storesLoading,
    error: storesError,
    selectedStore,
    selectedStoreId,
    selectStore,
  } = useStore();
  const [phone, setPhone] = useState("");
  const [password, setPassword] = useState("");
  const [loginError, setLoginError] = useState("");
  const [view, setView] = useState<View>("dashboard");
  const { toasts, toast, dismiss } = useToast();

  const handleLogin = useCallback(
    async (event: React.FormEvent) => {
      event.preventDefault();
      setLoginError("");
      try {
        await login({ phone: phone.trim(), password });
        toast({ title: t("common.saved"), variant: "success" });
      } catch (caught) {
        setLoginError(
          caught instanceof Error ? caught.message : t("error.generic"),
        );
      }
    },
    [phone, password, t, toast],
  );

  const handleLogout = useCallback(async () => {
    try {
      await logout();
    } finally {
      signOut();
      setView("dashboard");
    }
  }, [signOut]);

  if (status === "loading") {
    return (
      <div style={{ display: "grid", placeItems: "center", minHeight: "100dvh" }}>
        <Spinner large />
      </div>
    );
  }

  if (status === "anonymous") {
    return (
      <div style={{ display: "grid", placeItems: "center", minHeight: "100dvh" }}>
        <Card style={{ maxWidth: 420, width: "92%" }}>
          <CardBody style={{ display: "flex", flexDirection: "column", gap: "var(--s-4)" }}>
            <div style={{ textAlign: "center" }}>
              <h1 style={{ fontSize: "1.5rem", margin: 0 }}>{t("restaurant.loginTitle")}</h1>
              <p className="muted" style={{ margin: 0 }}>{t("restaurant.loginSub")}</p>
            </div>
            {loginError ? <Alert variant="error">{loginError}</Alert> : null}
            <form onSubmit={handleLogin} style={{ display: "flex", flexDirection: "column", gap: "var(--s-3)" }}>
              <Field label={t("auth.phone")} htmlFor="restaurant-phone" required>
                <Input
                  id="restaurant-phone"
                  inputMode="tel"
                  autoComplete="tel"
                  placeholder="+962 7X XXX XXXX"
                  value={phone}
                  onChange={(e) => setPhone(e.target.value)}
                  required
                  dir="ltr"
                />
              </Field>
              <Field label={t("auth.password")} htmlFor="restaurant-password" required>
                <Input
                  id="restaurant-password"
                  type="password"
                  autoComplete="current-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                  dir="ltr"
                />
              </Field>
              <Button type="submit" variant="primary" block>
                {t("auth.signIn")}
              </Button>
            </form>
            <p className="muted" style={{ textAlign: "center" }}>
              {t("restaurant.roleHint")}
            </p>
          </CardBody>
        </Card>
      </div>
    );
  }

  if (!selectedStoreId) {
    return (
      <div style={{ display: "grid", placeItems: "center", minHeight: "100dvh" }}>
        <Card style={{ maxWidth: 460, width: "92%" }}>
          <CardBody style={{ display: "flex", flexDirection: "column", gap: "var(--s-5)" }}>
            <div style={{ textAlign: "center" }}>
              <h1 style={{ fontSize: "1.5rem", margin: 0 }}>{t("restaurant.selectStoreTitle")}</h1>
            </div>
            {storesLoading ? <Spinner /> : null}
            {storesError ? <Alert variant="error">{String(storesError)}</Alert> : null}
            {stores.length === 0 ? (
              <EmptyState title={t("restaurant.noStoresTitle")} body={t("restaurant.noStoresBody")} />
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: "var(--s-3)" }}>
                {stores.map((store) => (
                  <Button
                    key={store.id}
                    variant="secondary"
                    block
                    onClick={() => selectStore(store.id)}
                  >
                    {store.name}
                    {store.branch_count > 0 ? ` (${store.branch_count} ${t("restaurant.branchesShort")})` : null}
                  </Button>
                ))}
              </div>
            )}
            <Button variant="ghost" block onClick={handleLogout}>
              {t("nav.signOut")}
            </Button>
          </CardBody>
        </Card>
      </div>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", minHeight: "100dvh" }}>
      <ToastRegion toasts={toasts} dismiss={dismiss} />
      <RestaurantShell
        store={selectedStore!}
        onLogout={handleLogout}
        view={view}
        setView={setView}
        toast={toast}
      />
    </div>
  );
}

/* ------------------------------------------------------------------ shell */

type RestaurantShellProps = {
  store: NonNullable<ReturnType<typeof useStore>["selectedStore"]>;
  onLogout: () => void;
  view: View;
  setView: (v: View) => void;
  toast: (t: { title: string; description?: string; variant: "success" | "error" | "info" }) => void;
};

function RestaurantShell({ store, onLogout, view, setView, toast }: RestaurantShellProps) {
  const { t, dir } = useI18n();
  const [navOpen, setNavOpen] = useState(false);
  const isMobile = typeof window !== "undefined" && window.innerWidth < 900;

  const navItems = [
    { id: "dashboard" as View, label: t("restaurant.tabDashboard"), icon: <IconOverview size={18} /> },
    { id: "branches" as View, label: t("restaurant.tabBranches"), icon: <IconBranch size={18} /> },
    { id: "menu" as View, label: t("restaurant.tabMenu"), icon: <IconMenuBook size={18} /> },
    { id: "orders" as View, label: t("restaurant.tabOrders"), icon: <IconReceipt size={18} /> },
    { id: "staff" as View, label: t("restaurant.tabStaff"), icon: <IconStaff size={18} /> },
    { id: "settings" as View, label: t("restaurant.tabSettings"), icon: <IconSettings size={18} /> },
  ];

  const side = dir === "rtl" ? "right" : "left";
  const start = dir === "rtl" ? "right" : "left";
  const end = dir === "rtl" ? "left" : "right";

  return (
    <div style={{ display: "flex", flex: 1, minHeight: 0, position: "relative" }}>
      {isMobile && navOpen && (
        <div
          style={{
            position: "fixed",
            inset: 0,
            zIndex: 60,
            background: "rgba(10,14,17,0.45)",
            [side]: "0",
            width: "100%",
          }}
          onClick={() => setNavOpen(false)}
          aria-hidden="true"
        />
      )}
      <aside
        style={{
          position: isMobile ? "fixed" : "sticky",
          top: 0,
          insetBlock: 0,
          zIndex: 50,
          width: isMobile ? "min(300px, 84vw)" : "272px",
          transform: isMobile
            ? navOpen
              ? "translateX(0)"
              : `translateX(${dir === "rtl" ? "105%" : "-105%"})`
            : "translateX(0)",
          transition: "transform 240ms cubic-bezier(0.22,1,0.36,1)",
          background: "var(--surface)",
          [start === "right" ? "borderInlineStart" : "borderInlineEnd"]: "1px solid var(--line)",
          display: "flex",
          flexDirection: "column",
          boxShadow: isMobile ? "var(--shadow-lg)" : "none",
        }}
      >
        <div style={{ padding: "var(--s-4)", display: "flex", alignItems: "center", gap: "var(--s-3)" }}>
          <div style={{ display: "grid", placeItems: "center", inlineSize: "36px", blockSize: "36px", borderRadius: "var(--r-md)", background: "var(--primary-soft)", color: "var(--primary-deep)", fontWeight: 700 }}>
            S
          </div>
          <div style={{ fontWeight: 700, fontSize: "1.1rem", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
            {store.name}
          </div>
        </div>
        <nav style={{ flex: 1, overflowY: "auto", padding: "var(--s-2) 0" }}>
          {navItems.map((item) => {
            const active = view === item.id;
            return (
              <button
                key={item.id}
                onClick={() => {
                  setView(item.id);
                  if (isMobile) setNavOpen(false);
                }}
                style={{
                  width: "100%",
                  textAlign: start,
                  padding: "var(--s-3) var(--s-5)",
                  border: 0,
                  background: active ? "var(--surface-tint)" : "transparent",
                  color: active ? "var(--primary-deep)" : "var(--ink-soft)",
                  fontWeight: 600,
                  fontSize: "0.92rem",
                  display: "flex",
                  alignItems: "center",
                  gap: "var(--s-3)",
                  cursor: "pointer",
                  [start === "right" ? "borderInlineStart" : "borderInlineEnd"]:
                    active ? "3px solid var(--primary-deep)" : "3px solid transparent",
                }}
              >
                {item.icon}
                <span>{item.label}</span>
              </button>
            );
          })}
        </nav>
        <div style={{ padding: "var(--s-4)", borderBlockStart: "1px solid var(--line)" }}>
          <button
            onClick={onLogout}
            style={{
              width: "100%",
              textAlign: start,
              padding: "var(--s-3) var(--s-5)",
              border: 0,
              background: "transparent",
              color: "var(--ink-muted)",
              fontWeight: 600,
              fontSize: "0.9rem",
              display: "flex",
              alignItems: "center",
              gap: "var(--s-3)",
              cursor: "pointer",
            }}
          >
            <IconLogout size={16} /> <span>{t("nav.signOut")}</span>
          </button>
        </div>
      </aside>
      <main style={{ flex: 1, minWidth: 0, overflow: "hidden", display: "flex", flexDirection: "column" }}>
        <header
          style={{
            position: "sticky",
            top: 0,
            zIndex: 40,
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            padding: "var(--s-3) var(--s-5)",
            borderBlockEnd: "1px solid var(--line)",
            background: "rgba(10,14,17,0.85)",
            backdropFilter: "blur(10px)",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: "var(--s-3)" }}>
            {isMobile ? (
              <button
                onClick={() => setNavOpen(!navOpen)}
                style={{ background: "none", border: 0, color: "var(--ink)", cursor: "pointer", padding: "var(--s-2)", display: "grid", placeItems: "center" }}
                aria-label={t("nav.openNav")}
              >
                <IconMenuLines size={20} />
              </button>
            ) : null}
            <div style={{ display: "flex", flexDirection: "column", gap: "2px" }}>
              <div style={{ fontWeight: 700 }}>{store.name}</div>
              <div style={{ fontSize: "0.82rem", color: "var(--ink-muted)" }}>
                {store.branch_count} {t("restaurant.branchesShort")}
              </div>
            </div>
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: "var(--s-3)" }}>
            <button
              onClick={() => setView("settings")}
              style={{ background: "none", border: 0, color: "var(--ink-soft)", cursor: "pointer", padding: "var(--s-2)", fontSize: "0.9rem" }}
            >
              {t("settings.title")}
            </button>
          </div>
        </header>
        <div style={{ flex: 1, overflowY: "auto", padding: "var(--s-6) var(--s-5) var(--s-9)" }}>
          {view === "dashboard" && <RestaurantDashboard toast={toast} />}
          {view === "branches" && <RestaurantBranches toast={toast} />}
          {view === "menu" && <RestaurantMenu toast={toast} />}
          {view === "orders" && <RestaurantOrders toast={toast} />}
          {view === "staff" && <RestaurantStaff toast={toast} />}
          {view === "settings" && <RestaurantSettings toast={toast} />}
        </div>
      </main>
    </div>
  );
}

/* ------------------------------------------------------------------ dashboard */

function useReload(): [number, () => void] {
  const [key, setKey] = useState(0);
  const reload = useCallback(() => setKey((current) => current + 1), []);
  return [key, reload];
}

function RestaurantDashboard({ toast }: { toast: (t: Omit<Toast, "id">) => void }) {
  const { t } = useI18n();
  const { selectedStoreId } = useStore();
  const [stats, setStats] = useState<{ total: number; pending: number; active: number; delivered: number } | null>(null);
  const [recent, setRecent] = useState<StoreOrder[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [reloadKey, reload] = useReload();

  useEffect(() => {
    if (!selectedStoreId) return;
    setError(null);
    Promise.resolve().then(() => setLoading(true));
    listStoreOrders(selectedStoreId, 0, 50)
      .then((orders) => {
        setStats({
          total: orders.length,
          pending: orders.filter((o) => o.status === "pending").length,
          active: orders.filter((o) => ["accepted", "preparing", "ready", "out_for_delivery"].includes(o.status)).length,
          delivered: orders.filter((o) => o.status === "delivered").length,
        });
        setRecent(orders.slice(0, 8));
      })
      .catch(setError)
      .finally(() => setLoading(false));
  }, [selectedStoreId, reloadKey]);

  if (loading) return <Spinner />;
  if (error) return <ErrorState error={error} onRetry={reload} />;
  if (!stats) return null;

  return (
    <div>
      <PageHead title={t("restaurant.dashboardTitle")} subtitle={t("restaurant.dashboardSub")} />
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))", gap: "var(--s-4)" }}>
        <StatCard label={t("restaurant.statTotalOrders")} value={stats.total} variant="info" />
        <StatCard label={t("restaurant.statPending")} value={stats.pending} variant="warning" />
        <StatCard label={t("restaurant.statActive")} value={stats.active} variant="support" />
        <StatCard label={t("restaurant.statDelivered")} value={stats.delivered} variant="success" />
      </div>
      <div style={{ marginBlockStart: "var(--s-6)" }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "var(--s-2)", marginBlockEnd: "var(--s-3)" }}>
          <h2 style={{ fontSize: "1.05rem", margin: 0 }}>{t("orders.title")}</h2>
          <Button variant="ghost" size="sm" onClick={reload}>{t("orders.refresh")}</Button>
        </div>
        {recent.length === 0 ? (
          <EmptyState title={t("restaurant.noOrdersTitle")} body={t("restaurant.noOrdersBody")} />
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th scope="col">{t("restaurant.colOrder")}</th>
                  <th scope="col">{t("restaurant.colCustomer")}</th>
                  <th scope="col">{t("restaurant.colStatus")}</th>
                  <th scope="col">{t("restaurant.colTotal")}</th>
                </tr>
              </thead>
              <tbody>
                {recent.map((order) => (
                  <tr key={order.id}>
                    <td>
                      <span className="num" dir="ltr">#{order.id.slice(0, 8).toUpperCase()}</span>
                    </td>
                    <td>{order.customer_phone_e164 ?? t("common.none")}</td>
                    <td>{statusPill(order.status)}</td>
                    <td className="num" dir="ltr">{money(order.total, order.currency)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}

function StatCard({ label, value, variant }: { label: string; value: number; variant: string }) {
  const { t } = useI18n();
  const colors: Record<string, { bg: string; color: string }> = {
    info: { bg: "rgba(53, 214, 160, 0.13)", color: "#1fa87a" },
    warning: { bg: "rgba(245, 184, 65, 0.14)", color: "#b57426" },
    support: { bg: "rgba(255, 92, 57, 0.14)", color: "#d94120" },
    success: { bg: "rgba(53, 214, 160, 0.13)", color: "#1fa87a" },
  };
  const c = colors[variant];
  const badgeVariant = variant === "info" ? "info" : variant === "warning" ? "warning" : "success";
  return (
    <Card>
      <CardBody style={{ display: "flex", flexDirection: "column", gap: "var(--s-2)" }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
          <p className="muted" style={{ margin: 0, fontSize: "0.85rem" }}>{label}</p>
          <Badge variant={badgeVariant}>{t("orders.filterAll")}</Badge>
        </div>
        <span style={{ fontSize: "2rem", fontWeight: 700, color: c.color, fontVariantNumeric: "tabular-nums" }}>
          {value}
        </span>
      </CardBody>
    </Card>
  );
}

/* ------------------------------------------------------------------ branches */

function RestaurantBranches({ toast }: { toast: (t: Omit<Toast, "id">) => void }) {
  const { t } = useI18n();
  const { selectedStoreId } = useStore();
  const [branches, setBranches] = useState<Branch[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState("");
  const [address, setAddress] = useState("");
  const [timezone, setTimezone] = useState("Asia/Amman");
  const [selectedBranch, setSelectedBranch] = useState<Branch | null>(null);
  const [reloadKey, reload] = useReload();

  useEffect(() => {
    if (!selectedStoreId) return;
    setError(null);
    Promise.resolve().then(() => setLoading(true));
    listBranches(selectedStoreId)
      .then(setBranches)
      .catch(setError)
      .finally(() => setLoading(false));
  }, [selectedStoreId, reloadKey]);

  const handleAdd = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!selectedStoreId) return;
    setAdding(true);
    try {
      const created = await createBranch(selectedStoreId, {
        name: name.trim(),
        timezone_name: timezone,
        address: address.trim() || null,
      } as BranchCreatePayload);
      toast({ title: t("branches.createSuccess"), variant: "success" });
      setName("");
      setAddress("");
      setBranches((prev) => [created, ...prev]);
    } catch (caught) {
      toast({
        title: t("error.server"),
        description: caught instanceof Error ? caught.message : String(caught),
        variant: "error",
      });
    } finally {
      setAdding(false);
    }
  };

  if (loading) return <Spinner />;
  if (error) return <ErrorState error={error} onRetry={reload} />;

  return (
    <div>
      <PageHead title={t("restaurant.branchesTitle")} subtitle={t("restaurant.branchesSub")} />
      {selectedBranch && (
        <Card style={{ marginBlockEnd: "var(--s-4)" }}>
          <CardBody>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "var(--s-2)", marginBlockEnd: "var(--s-3)" }}>
              <strong>{selectedBranch.name}</strong>
              <Button variant="ghost" size="sm" onClick={() => setSelectedBranch(null)}>{t("common.close")}</Button>
            </div>
            <dl style={{ display: "grid", gridTemplateColumns: "max-content 1fr", gap: "var(--s-2) var(--s-4)", margin: 0 }}>
              <dt className="muted">{t("branches.fieldAddress")}</dt>
              <dd style={{ margin: 0 }}>{selectedBranch.address ?? t("common.none")}</dd>
              <dt className="muted">{t("branches.fieldTimezone")}</dt>
              <dd style={{ margin: 0 }} dir="ltr">{selectedBranch.timezone_name}</dd>
              <dt className="muted">{t("restaurant.colStatus")}</dt>
              <dd style={{ margin: 0 }}><ActiveBadge active={selectedBranch.is_active} /></dd>
            </dl>
          </CardBody>
        </Card>
      )}
      <PermissionGate permission={PERMISSIONS.storeSettingsManage} fallback={<PermissionDenied />}>
        <div style={{ marginBlockEnd: "var(--s-4)" }}>
          <form onSubmit={handleAdd} style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: "var(--s-3)" }}>
            <Field label={t("branches.fieldName")} required>
              <Input value={name} onChange={(e) => setName(e.target.value)} required />
            </Field>
            <Field label={t("branches.fieldTimezone")} required>
              <Input value={timezone} onChange={(e) => setTimezone(e.target.value)} required />
            </Field>
            <Field label={t("branches.fieldAddress")}>
              <Input value={address} onChange={(e) => setAddress(e.target.value)} />
            </Field>
            <Button type="submit" variant="primary" loading={adding} disabled={adding || !name.trim()}>
              {t("branches.createSubmit")}
            </Button>
          </form>
        </div>
      </PermissionGate>
      {branches.length === 0 ? (
        <EmptyState title={t("restaurant.noBranchesTitle")} body={t("restaurant.noBranchesBody")} />
      ) : (
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">{t("restaurant.colBranch")}</th>
                <th scope="col">{t("restaurant.colAddress")}</th>
                <th scope="col">{t("restaurant.colStatus")}</th>
                <th scope="col">{t("common.actions")}</th>
              </tr>
            </thead>
            <tbody>
              {branches.map((branch) => (
                <tr key={branch.id}>
                  <td>{branch.name}</td>
                  <td className="muted">{branch.address ?? t("common.none")}</td>
                  <td><ActiveBadge active={branch.is_active} /></td>
                  <td>
                    <Button variant="secondary" size="sm" onClick={() => setSelectedBranch(branch)}>{t("common.view")}</Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ menu */

function RestaurantMenu({ toast }: { toast: (t: Omit<Toast, "id">) => void }) {
  const { t } = useI18n();
  const { selectedStoreId } = useStore();
  const [branches, setBranches] = useState<Branch[]>([]);
  const [selectedBranchId, setSelectedBranchId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [reloadKey, reload] = useReload();

  useEffect(() => {
    if (!selectedStoreId) return;
    setError(null);
    Promise.resolve().then(() => setLoading(true));
    listBranches(selectedStoreId)
      .then((rows) => {
        setBranches(rows);
        if (!selectedBranchId && rows.length > 0) setSelectedBranchId(rows[0].id);
      })
      .catch(setError)
      .finally(() => setLoading(false));
  }, [selectedStoreId, selectedBranchId, reloadKey]);

  if (loading) return <Spinner />;
  if (error) return <ErrorState error={error} onRetry={reload} />;
  if (!selectedStoreId) return <EmptyState title={t("store.noStoresTitle")} body={t("store.noStoresBody")} />;

  const selectedBranch = branches.find((b) => b.id === selectedBranchId) ?? null;

  return (
    <div>
      <PageHead title={t("restaurant.menuTitle")} subtitle={t("restaurant.menuSub")} />
      <div style={{ marginBlockEnd: "var(--s-4)" }}>
        <Field label={t("menu.selectBranch")} required>
          <Select
            value={selectedBranchId ?? ""}
            onChange={(e) => setSelectedBranchId(e.target.value || null)}
          >
            {branches.map((b) => (
              <option key={b.id} value={b.id}>{b.name}</option>
            ))}
          </Select>
        </Field>
      </div>
      {selectedBranch ? (
        <MenuCatalogView
          storeId={selectedStoreId}
          branchId={selectedBranch.id}
          branchName={selectedBranch.name}
          toast={toast}
        />
      ) : (
        <EmptyState title={t("menu.noBranch")} />
      )}
    </div>
  );
}

function MenuCatalogView({ storeId, branchId, branchName, toast }: { storeId: string; branchId: string; branchName: string; toast: (t: Omit<Toast, "id">) => void }) {
  const { t } = useI18n();
  const [menus, setMenus] = useState<Menu[]>([]);
  const [selectedMenuId, setSelectedMenuId] = useState<string | null>(null);
  const [catalog, setCatalog] = useState<MenuCatalog | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [editingItem, setEditingItem] = useState<string | null>(null);
  const [priceValue, setPriceValue] = useState("");
  const [reloadKey, reload] = useReload();

  useEffect(() => {
    setError(null);
    Promise.resolve().then(() => setLoading(true));
    listMenus(storeId, branchId)
      .then((rows) => {
        setMenus(rows);
        if (!selectedMenuId && rows.length > 0) setSelectedMenuId(rows[0].id);
      })
      .catch(setError)
      .finally(() => setLoading(false));
  }, [storeId, branchId, selectedMenuId, reloadKey]);

  useEffect(() => {
    if (!selectedMenuId) return;
    setError(null);
    Promise.resolve().then(() => setLoading(true));
    getMenuCatalog(storeId, branchId, selectedMenuId)
      .then(setCatalog)
      .catch(setError)
      .finally(() => setLoading(false));
  }, [storeId, branchId, selectedMenuId, reloadKey]);

  if (loading) return <Spinner />;
  if (error) return <ErrorState error={error} onRetry={reload} />;

  const selectedMenu = menus.find((m) => m.id === selectedMenuId) ?? null;

  const handleSetPrice = async (itemId: string, branchItem: { price: string; currency: string; is_available: boolean } | null) => {
    setEditingItem(itemId);
    try {
      await setItemPrice(storeId, branchId, itemId, {
        price: priceValue,
        currency: branchItem?.currency ?? "JOD",
        is_available: branchItem?.is_available ?? true,
      });
      toast({ title: t("menu.priceSuccess"), variant: "success" });
      setEditingItem(null);
      setPriceValue("");
    } catch (caught) {
      toast({
        title: t("error.server"),
        description: caught instanceof Error ? caught.message : String(caught),
        variant: "error",
      });
      setEditingItem(null);
    }
  };

  return (
    <div style={{ display: "grid", gridTemplateColumns: "260px 1fr", gap: "var(--s-4)", alignItems: "start" }}>
      <aside>
        <h3 style={{ fontSize: "1rem", marginBlockEnd: "var(--s-3)", color: "var(--ink-muted)" }}>
          {t("menu.branchMenu")}
        </h3>
        <div style={{ display: "flex", flexDirection: "column", gap: "var(--s-1)" }}>
          {menus.map((menu) => {
            const active = selectedMenuId === menu.id;
            return (
              <button
                key={menu.id}
                onClick={() => setSelectedMenuId(menu.id)}
                style={{
                  width: "100%",
                  textAlign: "left",
                  padding: "var(--s-3)",
                  border: 0,
                  background: active ? "var(--primary-soft)" : "transparent",
                  color: active ? "var(--primary-deep)" : "var(--ink)",
                  fontWeight: 600,
                  fontSize: "0.9rem",
                  borderRadius: "var(--r-sm)",
                  cursor: "pointer",
                  borderInlineStart: active ? "3px solid var(--primary-deep)" : "3px solid transparent",
                }}
              >
                {menu.name}
              </button>
            );
          })}
          {menus.length === 0 && (
            <div style={{ fontSize: "0.85rem", color: "var(--ink-muted)" }}>{t("menu.emptyTitle")}</div>
          )}
        </div>
      </aside>
      <main>
        {selectedMenu ? (
          <>
            <h2 style={{ fontSize: "1.25rem", marginBlockEnd: "var(--s-4)" }}>
              {selectedMenu.name}
            </h2>
            <CatalogRenderer
              catalog={catalog}
              toast={toast}
              storeId={storeId}
              branchId={branchId}
              menuId={selectedMenu.id}
              handleSetPrice={handleSetPrice}
              editingItem={editingItem}
              priceValue={priceValue}
              setPriceValue={setPriceValue}
              setEditingItem={setEditingItem}
            />
          </>
        ) : (
          <EmptyState title={t("menu.selectMenu")} body={t("menu.selectMenuHint")} />
        )}
      </main>
    </div>
  );
}

function CatalogRenderer({
  catalog,
  toast,
  storeId,
  branchId,
  menuId,
  handleSetPrice,
  editingItem,
  priceValue,
  setPriceValue,
  setEditingItem,
}: {
  catalog: MenuCatalog | null;
  toast: (t: Omit<Toast, "id">) => void;
  storeId: string;
  branchId: string;
  menuId: string;
  handleSetPrice: (itemId: string, branchItem: { price: string; currency: string; is_available: boolean } | null) => void;
  editingItem: string | null;
  priceValue: string;
  setPriceValue: (v: string) => void;
  setEditingItem: (id: string | null) => void;
}) {
  const { t } = useI18n();

  if (!catalog) {
    return <EmptyState title={t("menu.emptyTitle")} body={t("menu.emptyBody")} />;
  }

  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(260px, 1fr))", gap: "var(--s-4)" }}>
      {catalog.categories.map((category) => (
        <section
          key={category.id}
          style={{
            border: "1px solid var(--line)",
            borderRadius: "var(--r-md)",
            overflow: "hidden",
            background: "var(--surface)",
            display: "flex",
            flexDirection: "column",
          }}
        >
          <div
            style={{
              padding: "var(--s-3) var(--s-4)",
              borderBlockEnd: "1px solid var(--line)",
              background: "var(--surface-tint)",
            }}
          >
            <h3 style={{ margin: 0, fontSize: "1rem" }}>{category.name}</h3>
            {category.description && (
              <p className="muted" style={{ fontSize: "0.82rem", marginBlockStart: "2px" }}>
                {category.description}
              </p>
            )}
          </div>
          <div style={{ padding: "var(--s-4)", display: "flex", flexDirection: "column", gap: "var(--s-3)" }}>
            {category.items.length === 0 ? (
              <div className="muted" style={{ textAlign: "center", padding: "var(--s-5)" }}>
                {t("menu.itemsEmpty")}
              </div>
            ) : (
              category.items.map((item) => (
                <div
                  key={item.id}
                  style={{
                    border: "1px solid var(--line)",
                    borderRadius: "var(--r-sm)",
                    padding: "var(--s-3)",
                    background: "var(--surface-sunk)",
                    display: "flex",
                    flexDirection: "column",
                    gap: "var(--s-2)",
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "start", gap: "var(--s-2)" }}>
                    <div>
                      <div style={{ fontWeight: 700 }}>{item.name}</div>
                      {item.description && (
                        <p className="muted" style={{ fontSize: "0.85rem", marginBlockStart: "2px" }}>
                          {item.description}
                        </p>
                      )}
                    </div>
                    {item.branch_item ? (
                      <div style={{ textAlign: "right" }}>
                        <div className="num" dir="ltr" style={{ fontWeight: 700 }}>
                          {money(item.branch_item.price, item.branch_item.currency)}
                        </div>
                        <Badge variant={item.branch_item.is_available ? "success" : "neutral"}>
                          {item.branch_item.is_available ? t("menu.available") : t("menu.unavailable")}
                        </Badge>
                      </div>
                    ) : (
                      <div style={{ textAlign: "right" }}>
                        <span className="muted">{t("menu.noPrice")}</span>
                      </div>
                    )}
                  </div>
                  <div style={{ marginBlockStart: "var(--s-3)", display: "flex", gap: "var(--s-2)", alignItems: "center" }}>
                    <div style={{ flex: 1 }}>
                      <Field label={t("menu.price")}>
                        <Input
                          value={priceValue}
                          onChange={(e) => setPriceValue(e.target.value)}
                          placeholder="0.00"
                          dir="ltr"
                          style={{ width: 110 }}
                        />
                      </Field>
                    </div>
                    <Button
                      variant="primary"
                      size="sm"
                      onClick={() => handleSetPrice(item.id, item.branch_item)}
                      disabled={editingItem !== null && editingItem !== item.id}
                      loading={editingItem === item.id}
                    >
                      {t("menu.setPrice")}
                    </Button>
                    {editingItem === item.id && (
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => {
                          setEditingItem(null);
                          setPriceValue("");
                        }}
                      >
                        {t("common.cancel")}
                      </Button>
                    )}
                  </div>
                </div>
              ))
            )}
          </div>
        </section>
      ))}
    </div>
  );
}

/* ------------------------------------------------------------------ orders */

function RestaurantOrders({ toast }: { toast: (t: Omit<Toast, "id">) => void }) {
  const { t } = useI18n();
  const { selectedStoreId } = useStore();
  const { can } = usePermissions();
  const [orders, setOrders] = useState<StoreOrder[]>([]);
  const [filter, setFilter] = useState<"all" | "pending" | "active" | "delivered">("all");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [selectedOrder, setSelectedOrder] = useState<StoreOrder | null>(null);
  const [reloadKey, reload] = useReload();
  const manage = can(PERMISSIONS.ordersManage);

  useEffect(() => {
    if (!selectedStoreId) return;
    setError(null);
    Promise.resolve().then(() => setLoading(true));
    listStoreOrders(selectedStoreId, 0, 100)
      .then(setOrders)
      .catch(setError)
      .finally(() => setLoading(false));
  }, [selectedStoreId, reloadKey]);

  const filtered = orders.filter((o) => {
    if (filter === "pending") return o.status === "pending";
    if (filter === "active") return ["accepted", "preparing", "ready", "out_for_delivery"].includes(o.status);
    if (filter === "delivered") return o.status === "delivered";
    return true;
  });

  const filterChips = [
    { id: "all", label: t("common.all") },
    { id: "pending", label: t("restaurant.statPending") },
    { id: "active", label: t("restaurant.statActive") },
    { id: "delivered", label: t("restaurant.statDelivered") },
  ];

  if (loading) return <Spinner />;
  if (error) return <ErrorState error={error} onRetry={reload} />;

  const handleAction = async (orderId: string, status: "accepted" | "rejected") => {
    try {
      await updateOrderStatus(orderId, status);
      toast({ title: status === "accepted" ? t("orders.courierAssigned") : t("orders.rejectTitle"), variant: "success" });
      setOrders((prev) => prev.map((o) => (o.id === orderId ? { ...o, status } : o)));
      setSelectedOrder((prev) => prev && prev.id === orderId ? { ...prev, status } : prev);
    } catch (caught) {
      toast({
        title: t("orders.actionFailed"),
        description: caught instanceof Error ? caught.message : String(caught),
        variant: "error",
      });
    }
  };

  return (
    <div>
      <PageHead title={t("restaurant.ordersTitle")} subtitle={t("restaurant.ordersSub")} />
      {selectedOrder && (
        <Card style={{ marginBlockEnd: "var(--s-4)" }}>
          <CardBody>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "var(--s-2)", marginBlockEnd: "var(--s-3)" }}>
              <strong className="num" dir="ltr">#{selectedOrder.id.slice(0, 8).toUpperCase()}</strong>
              <Button variant="ghost" size="sm" onClick={() => setSelectedOrder(null)}>{t("common.close")}</Button>
            </div>
            <dl style={{ display: "grid", gridTemplateColumns: "max-content 1fr", gap: "var(--s-2) var(--s-4)", margin: 0 }}>
              <dt className="muted">{t("restaurant.colStatus")}</dt>
              <dd style={{ margin: 0 }}>{statusPill(selectedOrder.status)}</dd>
              <dt className="muted">{t("restaurant.colCustomer")}</dt>
              <dd style={{ margin: 0 }} dir="ltr">{selectedOrder.customer_phone_e164 ?? t("common.none")}</dd>
              <dt className="muted">{t("checkout.address")}</dt>
              <dd style={{ margin: 0 }}>{selectedOrder.delivery_address}</dd>
              {selectedOrder.customer_note && (
                <>
                  <dt className="muted">{t("checkout.note")}</dt>
                  <dd style={{ margin: 0 }}>{selectedOrder.customer_note}</dd>
                </>
              )}
              <dt className="muted">{t("restaurant.colTotal")}</dt>
              <dd style={{ margin: 0 }} className="num" dir="ltr">{money(selectedOrder.total, selectedOrder.currency)}</dd>
              <dt className="muted">{t("orders.createdAt")}</dt>
              <dd style={{ margin: 0 }}>{formatDateTime(selectedOrder.created_at)}</dd>
            </dl>
          </CardBody>
        </Card>
      )}
      <div style={{ marginBlockEnd: "var(--s-4)" }}>
        <div style={{ display: "flex", gap: "var(--s-2)", flexWrap: "wrap" }}>
          {filterChips.map((chip) => (
            <button
              key={chip.id}
              onClick={() => setFilter(chip.id as typeof filter)}
              style={{
                padding: "6px 12px",
                border: "1px solid " + (filter === chip.id ? "var(--primary-deep)" : "var(--line)"),
                borderRadius: "var(--r-pill)",
                background: filter === chip.id ? "var(--primary-soft)" : "transparent",
                color: filter === chip.id ? "var(--primary-deep)" : "var(--ink)",
                fontSize: "0.85rem",
                cursor: "pointer",
              }}
            >
              {chip.label}
            </button>
          ))}
        </div>
      </div>
      {filtered.length === 0 ? (
        <EmptyState title={t("restaurant.noOrdersTitle")} body={t("restaurant.noOrdersBody")} />
      ) : (
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">{t("restaurant.colOrder")}</th>
                <th scope="col">{t("restaurant.colCustomer")}</th>
                <th scope="col">{t("restaurant.colStatus")}</th>
                <th scope="col">{t("restaurant.colTotal")}</th>
                <th scope="col">{t("restaurant.colActions")}</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((order) => (
                <tr key={order.id}>
                  <td>
                    <span className="num" dir="ltr">#{order.id.slice(0, 8).toUpperCase()}</span>
                    <div className="muted" style={{ fontSize: "0.82rem" }}>
                      {formatDateTime(order.created_at)}
                    </div>
                  </td>
                  <td>{order.customer_phone_e164 ?? t("common.none")}</td>
                  <td>{statusPill(order.status)}</td>
                  <td className="num" dir="ltr">{money(order.total, order.currency)}</td>
                  <td>
                    <div style={{ display: "flex", gap: "var(--s-1)" }}>
                      {manage && order.status === "pending" && (
                        <Button size="sm" variant="secondary" onClick={() => handleAction(order.id, "accepted")}>
                          {t("restaurant.accept")}
                        </Button>
                      )}
                      {manage && order.status === "pending" && (
                        <Button size="sm" variant="danger" onClick={() => handleAction(order.id, "rejected")}>
                          {t("restaurant.reject")}
                        </Button>
                      )}
                      <Button size="sm" variant="ghost" onClick={() => setSelectedOrder(order)}>
                        {t("common.view")}
                      </Button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ staff */

function RestaurantStaff({ toast }: { toast: (t: Omit<Toast, "id">) => void }) {
  const { t } = useI18n();
  const { selectedStoreId } = useStore();
  const { can } = usePermissions();
  const [staff, setStaff] = useState<StaffMember[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [reloadKey, reload] = useReload();

  useEffect(() => {
    if (!selectedStoreId) return;
    setError(null);
    Promise.resolve().then(() => setLoading(true));
    listStaff(selectedStoreId)
      .then(setStaff)
      .catch(setError)
      .finally(() => setLoading(false));
  }, [selectedStoreId, reloadKey]);

  const canRead = can(PERMISSIONS.staffRead);

  if (loading) return <Spinner />;
  if (error) return <ErrorState error={error} onRetry={reload} />;

  return (
    <div>
      <PageHead title={t("restaurant.staffTitle")} subtitle={t("restaurant.staffSub")} />
      {!canRead ? <PermissionDenied /> : null}
      {staff.length === 0 ? (
        <EmptyState title={t("restaurant.noStaffTitle")} body={t("restaurant.noStaffBody")} />
      ) : (
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">{t("restaurant.colMember")}</th>
                <th scope="col">{t("restaurant.colRole")}</th>
                <th scope="col">{t("restaurant.colStatus")}</th>
              </tr>
            </thead>
            <tbody>
              {staff.map((member) => (
                <tr key={member.membership_id}>
                  <td>{member.phone_e164}</td>
                  <td>{member.role_name}</td>
                  <td>
                    <Badge variant={member.status === "active" ? "success" : "neutral"}>
                      {member.status}
                    </Badge>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="muted" style={{ marginBlockStart: "var(--s-4)" }}>
        {t("staff.readOnly")}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ settings */

function RestaurantSettings({ toast }: { toast: (t: Omit<Toast, "id">) => void }) {
  const { t } = useI18n();
  const { selectedStore, permissions } = useStore();

  if (!selectedStore) return null;

  return (
    <div>
      <PageHead title={t("restaurant.settingsTitle")} subtitle={t("restaurant.settingsSub")} />
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(240px, 1fr))", gap: "var(--s-4)" }}>
        <Card>
          <CardBody style={{ display: "flex", flexDirection: "column", gap: "var(--s-2)" }}>
            <p className="muted" style={{ margin: 0 }}>{t("restaurant.storeName")}</p>
            <span style={{ fontWeight: 700 }}>{selectedStore.name}</span>
          </CardBody>
        </Card>
        <Card>
          <CardBody style={{ display: "flex", flexDirection: "column", gap: "var(--s-2)" }}>
            <p className="muted" style={{ margin: 0 }}>{t("restaurant.branchCount")}</p>
            <span style={{ fontWeight: 700 }}>{selectedStore.branch_count}</span>
          </CardBody>
        </Card>
        <Card>
          <CardBody style={{ display: "flex", flexDirection: "column", gap: "var(--s-2)" }}>
            <p className="muted" style={{ margin: 0 }}>{t("restaurant.permissions")}</p>
            <span style={{ fontWeight: 700 }}>{permissions.length}</span>
          </CardBody>
        </Card>
      </div>
      <div style={{ marginBlockStart: "var(--s-6)" }}>
        <h3 style={{ fontSize: "1rem", marginBlockEnd: "var(--s-3)" }}>{t("settings.permissionsTitle")}</h3>
        <p className="muted">{t("settings.permissionsBody")}</p>
        {permissions.length === 0 ? (
          <div className="muted">{t("settings.noPermissions")}</div>
        ) : (
          <div style={{ display: "flex", flexWrap: "wrap", gap: "var(--s-2)" }}>
            {permissions.map((p) => (
              <span
                key={p}
                style={{
                  padding: "4px 10px",
                  border: "1px solid var(--line)",
                  borderRadius: "var(--r-pill)",
                  fontSize: "0.82rem",
                  color: "var(--ink-soft)",
                }}
              >
                {p}
              </span>
            ))}
          </div>
        )}
      </div>
      <div style={{ marginBlockStart: "var(--s-6)" }}>
        <h3 style={{ fontSize: "1rem", marginBlockEnd: "var(--s-3)" }}>{t("settings.languageTitle")}</h3>
        <p className="muted">{t("settings.languageBody")}</p>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ icons */

function IconOverview({ size = 18 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
      <rect x="3" y="3" width="7" height="9" rx="1.5" />
      <rect x="14" y="3" width="7" height="5" rx="1.5" />
      <rect x="14" y="12" width="7" height="9" rx="1.5" />
      <rect x="3" y="16" width="7" height="5" rx="1.5" />
    </svg>
  );
}
function IconBranch({ size = 18 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
      <path d="M3 9.5 5 4h14l2 5.5" />
      <path d="M4 9.5h16V20H4z" />
      <path d="M9 20v-5h6v5" />
      <path d="M3 9.5a3 3 0 0 0 6 0 3 3 0 0 0 6 0 3 3 0 0 0 6 0" />
    </svg>
  );
}
function IconMenuBook({ size = 18 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
      <path d="M5 4h9a3 3 0 0 1 3 3v13H8a3 3 0 0 1-3-3z" />
      <path d="M17 20h2V6a2 2 0 0 0-2-2" />
      <path d="M8.5 9h5M8.5 13h5" />
    </svg>
  );
}
function IconReceipt({ size = 18 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
      <path d="M6 3h12v18l-3-2-3 2-3-2-3 2z" />
      <path d="M9 8h6M9 12h6" />
    </svg>
  );
}
function IconStaff({ size = 18 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="9" cy="8" r="3.2" />
      <path d="M3.5 20a5.5 5.5 0 0 1 11 0" />
      <path d="M16 5.2a3 3 0 0 1 0 5.6" />
      <path d="M17.5 20a5.5 5.5 0 0 0-2.2-4.4" />
    </svg>
  );
}
function IconSettings({ size = 18 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="12" cy="12" r="3" />
      <path d="M19.4 15a1.7 1.7 0 0 0 .34 1.87l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.7 1.7 0 0 0-2.87 1.2V21a2 2 0 1 1-4 0v-.11A1.7 1.7 0 0 0 7 19.4a1.7 1.7 0 0 0-1.87.34l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.7 1.7 0 0 0 2.6 15a1.7 1.7 0 0 0-1.2-2.87H1.5a2 2 0 1 1 0-4h.11A1.7 1.7 0 0 0 4.6 7a1.7 1.7 0 0 0-.34-1.87l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.7 1.7 0 0 0 9 2.6h.11A2 2 0 1 1 13 2.6h.11A1.7 1.7 0 0 0 15 4.6a1.7 1.7 0 0 0 1.87-.34l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.7 1.7 0 0 0 21.4 9v.11a2 2 0 1 1 0 4h-.11A1.7 1.7 0 0 0 19.4 15z" />
    </svg>
  );
}
function IconLogout({ size = 18 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
      <path d="M15 4h3a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-3" />
      <path d="M10 17l-5-5 5-5" />
      <path d="M5 12h11" />
    </svg>
  );
}
function IconMenuLines({ size = 18 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
      <path d="M4 6h16M4 12h16M4 18h16" />
    </svg>
  );
}
