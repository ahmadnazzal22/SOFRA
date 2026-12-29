"use client";

import { useCallback, useEffect, useRef, useState, type CSSProperties } from "react";

import { LocaleProvider } from "@/app/components/locale-provider";
import { AuthProvider } from "@/app/components/auth-provider";
import {
  Badge,
  Button,
  Card,
  CardBody,
  CardHead,
  CardFoot,
  EmptyState,
  ErrorState,
  Field,
  Input,
  Spinner,
  Tabs,
  TabPanel,
} from "@/app/components/ui";
import { useI18n, type Translate } from "@/app/components/locale-provider";
import {
  acceptOffer,
  CourierApiError,
  courierDeliveries,
  courierDelivery,
  courierLogin,
  courierLogout,
  courierOffers,
  courierWallet,
  rejectOffer,
} from "@/app/lib/courier";
import type { CourierDelivery, CourierOffer, CourierWallet } from "@/app/lib/types";
import { formatPrice } from "@/app/lib/format";

type View = "login" | "dashboard";
type Tab = "deliveries" | "offers" | "tracking" | "wallet";
type ToastVariant = "success" | "error" | "info";
type BadgeVariant = "neutral" | "success" | "warning" | "danger" | "info" | "support";

type Toast = {
  id: string;
  title: string;
  variant: ToastVariant;
};

function useToast() {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const toast = useCallback(
    (t: Omit<Toast, "id">) => {
      const id = Math.random().toString(36).slice(2);
      setToasts((prev) => [...prev, { ...t, id }]);
      setTimeout(() => setToasts((prev) => prev.filter((x) => x.id !== id)), 4000);
    },
    [],
  );
  const dismiss = useCallback((id: string) => setToasts((prev) => prev.filter((x) => x.id !== id)), []);
  return { toasts, toast, dismiss };
}

const colors: Record<ToastVariant, { bg: string; color: string }> = {
  info: { bg: "rgba(53, 214, 160, 0.13)", color: "#1fa87a" },
  success: { bg: "rgba(53, 214, 160, 0.13)", color: "#1fa87a" },
  error: { bg: "rgba(255, 92, 57, 0.14)", color: "#d94120" },
};

export default function CourierPage() {
  return (
    <LocaleProvider>
      <AuthProvider>
        <CourierPageBody />
      </AuthProvider>
    </LocaleProvider>
  );
}

function CourierPageBody() {
  const { t, dir } = useI18n();
  const { toasts, toast, dismiss } = useToast();
  const [view, setView] = useState<View>("login");
  const [tab, setTab] = useState<Tab>("deliveries");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [loginError, setLoginError] = useState("");
  const [busy, setBusy] = useState(false);

  const handleLogin = useCallback(
    async (event: React.FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      setLoginError("");
      setBusy(true);
      try {
        await courierLogin(username, password);
        setView("dashboard");
      } catch (caught) {
        const message =
          caught instanceof CourierApiError
            ? caught.message
            : t("courier.errorNetwork");
        setLoginError(message);
        toast({ title: message, variant: "error" });
      } finally {
        setBusy(false);
      }
    },
    [username, password, t, toast],
  );

  const handleLogout = useCallback(async () => {
    await courierLogout().catch(() => undefined);
    setPassword("");
    setView("login");
    setTab("deliveries");
  }, []);

  const startDir = dir === "rtl" ? "right" : "left";
  const endDir = dir === "rtl" ? "left" : "right";

  return (
    <div style={pageStyle(dir, startDir, endDir)}>
      {toasts.map((tst) => (
        <div key={tst.id} style={toastStyle(tst.variant)}>
          <span style={{ fontWeight: 600 }}>{tst.title}</span>
          <Button variant="ghost" size="sm" onClick={() => dismiss(tst.id)} style={closeBtnStyle()}>
            ×
          </Button>
        </div>
      ))}
      {view === "login" ? (
        <LoginPanel
          t={t}
          username={username}
          password={password}
          setUsername={setUsername}
          setPassword={setPassword}
          loginError={loginError}
          busy={busy}
          handleLogin={handleLogin}
          startDir={startDir}
          endDir={endDir}
        />
      ) : (
        <DashboardShell
          t={t}
          dir={dir}
          startDir={startDir}
          endDir={endDir}
          tab={tab}
          setTab={setTab}
          onLogout={handleLogout}
        />
      )}
    </div>
  );
}

function LoginPanel({
  t,
  username,
  password,
  setUsername,
  setPassword,
  loginError,
  busy,
  handleLogin,
  startDir,
  endDir,
}: {
  t: Translate;
  username: string;
  password: string;
  setUsername: (v: string) => void;
  setPassword: (v: string) => void;
  loginError: string;
  busy: boolean;
  handleLogin: (e: React.FormEvent<HTMLFormElement>) => void;
  startDir: string;
  endDir: string;
}) {
  return (
    <section style={loginSectionStyle(startDir, endDir)}>
        <Card className="card">
          <CardHead title={t("courier.loginTitle")} subtitle={t("courier.loginSub")} />
          <CardBody className="card-body">
          <p className="muted small" style={{ margin: 0 }}>{t("courier.roleHint")}</p>
          <form onSubmit={handleLogin} style={formStyle()}>
            <Field label={t("customer.phone")} required>
              <Input
                id="courier-username"
                name="username"
                type="text"
                autoComplete="username"
                placeholder="+962 79 000 0000"
                required
                value={username}
                onChange={(e) => setUsername(e.target.value)}
              />
            </Field>
            <Field label={t("customer.password")} required>
              <Input
                id="courier-password"
                name="password"
                type="password"
                autoComplete="current-password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </Field>
            {loginError && (
              <div style={errorTextStyle()}>{loginError}</div>
            )}
            <Button
              type="submit"
              variant="primary"
              block
              loading={busy}
              disabled={busy || !username || !password}
            >
              {t("customer.signIn")}
            </Button>
          </form>
        </CardBody>
      </Card>
    </section>
  );
}

function DashboardShell({
  t,
  dir,
  startDir,
  endDir,
  tab,
  setTab,
  onLogout,
}: {
  t: Translate;
  dir: string;
  startDir: string;
  endDir: string;
  tab: Tab;
  setTab: (id: Tab) => void;
  onLogout: () => void;
}) {
  return (
    <div style={shellStyle(dir)}>
      <header style={headStyle(startDir, endDir)}>
        <div>
          <h1 style={h1Style()}>{t("courier.dashboardTitle")}</h1>
          <p className="muted" style={{ margin: 0 }}>{t("courier.dashboardSub")}</p>
        </div>
        <Button variant="ghost" size="sm" onClick={onLogout}>
          {t("nav.signOut")}
        </Button>
      </header>
      <Tabs
        items={[
          { id: "deliveries", label: t("courier.tabDeliveries") },
          { id: "offers", label: t("courier.tabOffers") },
          { id: "tracking", label: t("courier.tabTracking") },
          { id: "wallet", label: t("courier.tabWallet") },
        ]}
        value={tab}
        onChange={(id) => setTab(id as Tab)}
        label={t("customer.navLabel")}
        baseId="courier-nav"
      />
      <div style={panelsStyle(startDir, endDir)}>
        <TabPanel id="deliveries" baseId="courier-nav" hidden={tab !== "deliveries"}>
          <DeliveriesPanel t={t} startDir={startDir} endDir={endDir} />
        </TabPanel>
        <TabPanel id="offers" baseId="courier-nav" hidden={tab !== "offers"}>
          <OffersPanel t={t} startDir={startDir} endDir={endDir} />
        </TabPanel>
        <TabPanel id="tracking" baseId="courier-nav" hidden={tab !== "tracking"}>
          <TrackingPanel t={t} startDir={startDir} endDir={endDir} />
        </TabPanel>
        <TabPanel id="wallet" baseId="courier-nav" hidden={tab !== "wallet"}>
          <WalletPanel t={t} startDir={startDir} endDir={endDir} />
        </TabPanel>
      </div>
    </div>
  );
}

type DeliveriesPanelProps = { t: Translate; startDir: string; endDir: string };

function DeliveriesPanel({ t, startDir, endDir }: DeliveriesPanelProps) {
  const { toast } = useToast();
  const [data, setData] = useState<CourierDelivery[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const cancelled = useRef(false);

  useEffect(() => {
    cancelled.current = false;
    (async () => {
      setBusy(true);
      try {
        const data = await courierDeliveries(20);
        if (!cancelled.current) setData(data);
      } catch (caught) {
        if (!cancelled.current) {
          const msg = caught instanceof CourierApiError ? caught.message : t("courier.errorNetwork");
          setError(msg);
          toast({ title: msg, variant: "error" });
        }
      } finally {
        if (!cancelled.current) setBusy(false);
      }
    })();
    return () => {
      cancelled.current = true;
    };
  }, [t, toast]);

  if (busy) return <Spinner />;
  if (error) return <ErrorState message={error} />;
  if (!data || data.length === 0)
    return <EmptyState title={t("courier.noDeliveries")} body={t("courier.dashboardSub")} />;

  return (
    <div className="table-wrap">
      <table className="data-table">
        <thead>
          <tr>
            <th>{t("customer.colOrder")}</th>
            <th>{t("customer.colStatus")}</th>
            <th>{t("orders.customer")}</th>
            <th className="num" dir="ltr">{t("courier.offerTotal")}</th>
            <th>{t("courier.offerAddress")}</th>
          </tr>
        </thead>
        <tbody>
          {data.map((d) => (
            <tr key={d.order_id}>
              <td>{d.order_id}</td>
              <td>
                <Badge variant={deliveryStateVariant(d.state)}>{d.state}</Badge>
              </td>
              <td>{d.courier.phone_e164}</td>
              <td className="num" dir="ltr">
                {d.total != null ? formatPrice(d.total, d.currency ?? "JOD") : "—"}
              </td>
              <td>{d.delivery_address ?? "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function deliveryStateVariant(state: string): BadgeVariant {
  switch (state) {
    case "delivered":
      return "success";
    case "picked_up":
    case "assigned":
      return "info";
    case "delivery_failed":
    case "cancelled":
      return "danger";
    default:
      return "warning";
  }
}

type OffersPanelProps = { t: Translate; startDir: string; endDir: string };

function OffersPanel({ t, startDir, endDir }: OffersPanelProps) {
  const { toast } = useToast();
  const [data, setData] = useState<CourierOffer[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [accepting, setAccepting] = useState<string | null>(null);
  const cancelled = useRef(false);

  useEffect(() => {
    cancelled.current = false;
    (async () => {
      setBusy(true);
      try {
        const data = await courierOffers(20);
        if (!cancelled.current) setData(data);
      } catch (caught) {
        if (!cancelled.current) {
          const msg = caught instanceof CourierApiError ? caught.message : t("courier.errorNetwork");
          setError(msg);
          toast({ title: msg, variant: "error" });
        }
      } finally {
        if (!cancelled.current) setBusy(false);
      }
    })();
    return () => {
      cancelled.current = true;
    };
  }, [t, toast]);

  const handleAccept = async (offerId: string) => {
    setAccepting(offerId);
    try {
      await acceptOffer(offerId);
      setData((prev) => prev?.filter((o) => o.id !== offerId) ?? []);
      toast({ title: t("orders.offerPublished"), variant: "success" });
    } catch (caught) {
      const msg = caught instanceof CourierApiError ? caught.message : t("courier.errorNetwork");
      setError(msg);
      toast({ title: msg, variant: "error" });
    } finally {
      setAccepting(null);
    }
  };

  const handleReject = async (offerId: string) => {
    try {
      await rejectOffer(offerId);
      setData((prev) => prev?.filter((o) => o.id !== offerId) ?? []);
      toast({ title: t("orders.rejectTitle"), variant: "info" });
    } catch (caught) {
      const msg = caught instanceof CourierApiError ? caught.message : t("courier.errorNetwork");
      setError(msg);
      toast({ title: msg, variant: "error" });
    }
  };

  if (busy) return <Spinner />;
  if (error) return <ErrorState message={error} />;
  if (!data || data.length === 0)
    return <EmptyState title={t("courier.noOffers")} body={t("courier.dashboardSub")} />;

  return (
    <div style={offersGridStyle(startDir, endDir)}>
      {data.map((offer) => (
        <Card key={offer.id} className="card">
          <CardHead title={t("customer.colOrder")} subtitle={offer.id} />
          <CardBody className="card-body">
            <div className="cluster-between">
              <span>{t("courier.offerItems")}</span>
              <span className="num" dir="ltr">{offer.item_count}</span>
            </div>
            <div className="cluster-between">
              <span>{t("courier.offerTotal")}</span>
              <span className="num" dir="ltr" style={{ fontWeight: 700 }}>
                {formatPrice(offer.total, offer.currency)}
              </span>
            </div>
            <div className="cluster-between">
              <span>{t("courier.offerAddress")}</span>
              <span>{offer.delivery_address}</span>
            </div>
            {offer.expires_at && (
              <div className="cluster-between">
                <span>{t("courier.offerExpires")}</span>
                <span dir="ltr" style={{ fontSize: "0.85rem", color: "var(--ink-muted)" }}>
                  {offer.expires_at}
                </span>
              </div>
            )}
          </CardBody>
          <CardFoot>
            <Button
              variant="primary"
              onClick={() => handleAccept(offer.id)}
              disabled={accepting === offer.id}
              loading={accepting === offer.id}
            >
              {t("courier.btnAccept")}
            </Button>
            <Button variant="ghost" onClick={() => handleReject(offer.id)}>
              {t("courier.btnReject")}
            </Button>
          </CardFoot>
        </Card>
      ))}
    </div>
  );
}

type TrackingPanelProps = { t: Translate; startDir: string; endDir: string };

function TrackingPanel({ t, startDir, endDir }: TrackingPanelProps) {
  const { toast } = useToast();
  const [data, setData] = useState<CourierDelivery | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [orderId, setOrderId] = useState("");

  const handleLoad = async () => {
    if (!orderId) return;
    setBusy(true);
    setError(null);
    setData(null);
    try {
      const d = await courierDelivery(orderId);
      setData(d);
    } catch (caught) {
      const msg = caught instanceof CourierApiError ? caught.message : t("courier.errorNetwork");
      setError(msg);
      toast({ title: msg, variant: "error" });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div style={trackingPanelStyle(startDir, endDir)}>
      <Field label={t("customer.colOrder")} required>
        <Input
          id="tracking-order-id"
          type="text"
          placeholder={t("courier.trackOrder")}
          value={orderId}
          onChange={(e) => setOrderId(e.target.value)}
        />
      </Field>
      <Button variant="primary" onClick={handleLoad} disabled={!orderId || busy}>
        {t("orders.trackCourier")}
      </Button>
      {error && <div style={errorTextStyle()}>{error}</div>}
    {data && (
      <Card className="card">
        <CardHead title={t("customer.colOrder")} subtitle={data.order_id} />
        <CardBody className="card-body">
          <div className="cluster-between">
            <span>{t("customer.colStatus")}</span>
            <Badge variant={deliveryStateVariant(data.state)}>{data.state}</Badge>
          </div>
          {data.branch_name && (
            <div className="cluster-between">
              <span>{t("customer.branch")}</span>
              <span>{data.branch_name}</span>
            </div>
          )}
          {data.delivery_address && (
            <div className="cluster-between">
              <span>{t("courier.offerAddress")}</span>
              <span>{data.delivery_address}</span>
            </div>
          )}
          {data.total != null && (
            <div className="cluster-between">
              <span>{t("orders.total")}</span>
              <span className="num" dir="ltr" style={{ fontWeight: 700 }}>
                {formatPrice(data.total, data.currency ?? "JOD")}
              </span>
            </div>
          )}
          {data.remaining_distance_m != null && (
            <div className="cluster-between">
              <span>{t("courier.distanceRemaining")}</span>
              <span dir="ltr" className="num">{data.remaining_distance_m} m</span>
            </div>
          )}
          {data.estimated_minutes_remaining != null && (
            <div className="cluster-between">
              <span>{t("courier.eta")}</span>
              <span dir="ltr" className="num">{data.estimated_minutes_remaining} min</span>
            </div>
          )}
          {data.latest_location && (
            <div className="cluster-between">
              <span>{t("orders.courierPosition")}</span>
              <span dir="ltr" className="num" style={{ fontSize: "0.85rem", color: "var(--ink-muted)" }}>
                {data.latest_location.latitude}, {data.latest_location.longitude}
              </span>
            </div>
          )}
        </CardBody>
      </Card>
    )}
    </div>
  );
}

type WalletPanelProps = { t: Translate; startDir: string; endDir: string };

function WalletPanel({ t, startDir, endDir }: WalletPanelProps) {
  const { toast } = useToast();
  const [data, setData] = useState<CourierWallet | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const cancelled = useRef(false);

  useEffect(() => {
    cancelled.current = false;
    (async () => {
      setBusy(true);
      try {
        const data = await courierWallet(100);
        if (!cancelled.current) setData(data);
      } catch (caught) {
        if (!cancelled.current) {
          const msg = caught instanceof CourierApiError ? caught.message : t("courier.errorNetwork");
          setError(msg);
          toast({ title: msg, variant: "error" });
        }
      } finally {
        if (!cancelled.current) setBusy(false);
      }
    })();
    return () => {
      cancelled.current = true;
    };
  }, [t, toast]);

  if (busy) return <Spinner />;
  if (error) return <ErrorState message={error} />;
  if (!data) return <EmptyState title={t("courier.walletBalance")} />;

  return (
    <div className="wallet-panel">
      <Card className="card">
        <CardHead title={t("courier.walletBalance")} />
        <CardBody className="card-body">
          {data.blocked && (
            <div style={alertStyle("warning")}>{t("courier.walletBlocked")}</div>
          )}
          <div className="cluster-between">
            <span>{t("courier.walletCollected")}</span>
            <span className="num" dir="ltr" style={{ fontWeight: 700 }}>
              {formatPrice(data.balance, data.currency)}
            </span>
          </div>
          <div className="cluster-between">
            <span>{t("courier.walletSettled")}</span>
            <span className="num" dir="ltr">{formatPrice(data.limit, data.currency)}</span>
          </div>
        </CardBody>
      </Card>
      <div className="section-head">
        <h3 style={{ margin: 0, fontSize: "1rem" }}>{t("orders.items")}</h3>
      </div>
      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>{t("customer.colOrder")}</th>
              <th>{t("customer.colStatus")}</th>
              <th className="num" dir="ltr">{t("courier.walletCollected")}</th>
              <th>{t("customer.colDate")}</th>
            </tr>
          </thead>
          <tbody>
            {data.transactions.map((tx) => (
              <tr key={tx.id}>
                <td>{tx.order_id ?? "—"}</td>
                <td>
                  {tx.direction === "collected" ? t("courier.walletCollected") : t("courier.walletSettled")}
                </td>
                <td className="num" dir="ltr">
                  {formatPrice(tx.amount, tx.currency)}
                </td>
                <td>{tx.occurred_at}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ styles */

function pageStyle(dir: string, startDir: string, endDir: string): CSSProperties {
  return {
    direction: dir as "ltr" | "rtl",
    minHeight: "100vh",
    background: "var(--paper)",
    color: "var(--ink)",
    fontFamily: "system-ui, -apple-system, Segoe UI, Roboto, Helvetica, Arial, sans-serif",
    padding: "var(--s-4)",
  } as CSSProperties;
}

function toastStyle(variant: ToastVariant): CSSProperties {
  return {
    position: "fixed",
    top: "var(--s-4)",
    right: "var(--s-4)",
    left: "var(--s-4)",
    zIndex: 50,
    display: "flex",
    alignItems: "center",
    justifyContent: "space-between",
    gap: "var(--s-2)",
    padding: `var(--s-3) var(--s-4)`,
    borderRadius: "var(--r-md)",
    background: colors[variant].bg,
    color: colors[variant].color,
    fontSize: "0.85rem",
    border: "1px solid var(--line)",
    boxShadow: "var(--shadow-md)",
  } as CSSProperties;
}

function closeBtnStyle(): CSSProperties {
  return {
    background: "transparent",
    border: "none",
    color: "inherit",
    cursor: "pointer",
    fontSize: "1.25rem",
    padding: 0,
    lineHeight: 1,
  } as CSSProperties;
}

function loginSectionStyle(startDir: string, endDir: string): CSSProperties {
  return {
    display: "flex",
    flexDirection: "column",
    alignItems: "center",
    justifyContent: "center",
    minHeight: "100vh",
    padding: "var(--s-4)",
  } as CSSProperties;
}

function cardStyle(): CSSProperties {
  return {
    maxWidth: 420,
    width: "100%",
    margin: "0 auto",
    border: "1px solid var(--line)",
    borderRadius: "var(--r-lg)",
    background: "var(--paper)",
  } as CSSProperties;
}

function cardBodyStyle(): CSSProperties {
  return {
    display: "flex",
    flexDirection: "column",
    gap: "var(--s-3)",
    padding: "var(--s-5)",
  } as CSSProperties;
}

function formStyle(): CSSProperties {
  return {
    display: "flex",
    flexDirection: "column",
    gap: "var(--s-3)",
  } as CSSProperties;
}

function errorTextStyle(): CSSProperties {
  return {
    marginTop: "var(--s-2)",
    color: "#d94120",
    fontSize: "0.85rem",
  } as CSSProperties;
}

function shellStyle(dir: string): CSSProperties {
  return {
    maxWidth: 1100,
    margin: "0 auto",
    padding: `0 var(--s-4) var(--s-8)`,
    direction: dir as "ltr" | "rtl",
  } as CSSProperties;
}

function headStyle(startDir: string, endDir: string): CSSProperties {
  return {
    display: "flex",
    alignItems: "center",
    justifyContent: "space-between",
    marginBlockEnd: "var(--s-5)",
  } as CSSProperties;
}

function h1Style(): CSSProperties {
  return {
    margin: 0,
    fontSize: "1.25rem",
  } as CSSProperties;
}

function panelsStyle(startDir: string, endDir: string): CSSProperties {
  return {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fill, minmax(300px, 1fr))",
    gap: "var(--s-4)",
  } as CSSProperties;
}

function tableWrapStyle(startDir: string, endDir: string): CSSProperties {
  return {
    overflowX: "auto",
    marginBlockStart: "var(--s-4)",
  } as CSSProperties;
}

function dataTableStyle(): CSSProperties {
  return {
    width: "100%",
    borderCollapse: "collapse",
    fontSize: "0.85rem",
  } as CSSProperties;
}

function tableRowStyle(): CSSProperties {
  return {
    borderBottom: "1px solid var(--line)",
  } as CSSProperties;
}

function cellStyle(): CSSProperties {
  return {
    padding: `var(--s-2) var(--s-3)`,
    textAlign: "left",
  } as CSSProperties;
}

function offersGridStyle(startDir: string, endDir: string): CSSProperties {
  return {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fill, minmax(320px, 1fr))",
    gap: "var(--s-4)",
  } as CSSProperties;
}

function offerCardStyle(): CSSProperties {
  return {
    border: "1px solid var(--line)",
    borderRadius: "var(--r-md)",
    background: "var(--paper)",
    overflow: "hidden",
    display: "flex",
    flexDirection: "column",
  } as CSSProperties;
}

function clusterBetweenStyle(startDir: string, endDir: string): CSSProperties {
  return {
    display: "flex",
    alignItems: "center",
    justifyContent: "space-between",
    gap: "var(--s-2)",
    marginBlockEnd: "var(--s-2)",
    fontSize: "0.85rem",
  } as CSSProperties;
}

function cardFootStyle(startDir: string, endDir: string): CSSProperties {
  return {
    display: "flex",
    gap: "var(--s-2)",
    padding: `var(--s-3) var(--s-5)`,
    borderTop: "1px solid var(--line)",
  } as CSSProperties;
}

function trackingPanelStyle(startDir: string, endDir: string): CSSProperties {
  return {
    maxWidth: 520,
    margin: "0 auto",
  } as CSSProperties;
}

function walletPanelStyle(startDir: string, endDir: string): CSSProperties {
  return {
    maxWidth: 700,
    margin: "0 auto",
  } as CSSProperties;
}

function sectionHeadStyle(startDir: string, endDir: string): CSSProperties {
  return {
    display: "flex",
    alignItems: "end",
    justifyContent: "space-between",
    margin: `var(--s-5) 0 var(--s-3)`,
  } as CSSProperties;
}

function alertStyle(variant: "warning" | "error" | "info" | "success"): CSSProperties {
  const base: CSSProperties = {
    padding: `var(--s-2) var(--s-3)`,
    borderRadius: "var(--r-sm)",
    fontSize: "0.85rem",
    marginBlockEnd: "var(--s-3)",
  };
  const variantStyles: Record<string, CSSProperties> = {
    warning: { backgroundColor: "rgba(245, 184, 65, 0.14)", color: "#b57426" },
    error: { backgroundColor: "rgba(255, 92, 57, 0.14)", color: "#d94120" },
    info: { backgroundColor: "rgba(53, 214, 160, 0.13)", color: "#1fa87a" },
    success: { backgroundColor: "rgba(53, 214, 160, 0.13)", color: "#1fa87a" },
  };
  return { ...base, ...(variantStyles[variant] ?? {}) } as CSSProperties;
}
