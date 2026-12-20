"use client";

import { useCallback, useEffect, useState } from "react";

import { LocaleProvider } from "@/app/components/locale-provider";
import { AuthProvider } from "@/app/components/auth-provider";
import { Button } from "@/app/components/ui";
import { Card } from "@/app/components/ui";
import { CardBody } from "@/app/components/ui";
import { CardFoot } from "@/app/components/ui";
import { CardHead } from "@/app/components/ui";
import { EmptyState } from "@/app/components/ui";
import { ErrorState } from "@/app/components/ui";
import { Field } from "@/app/components/ui";
import { Input } from "@/app/components/ui";
import { Spinner } from "@/app/components/ui";
import { Tabs, TabPanel } from "@/app/components/ui";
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
  const { t } = useI18n();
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
        setLoginError(
          caught instanceof CourierApiError
            ? caught.message
            : "حدث خطأ غير متوقع.",
        );
      } finally {
        setBusy(false);
      }
    },
    [username, password],
  );

  const handleLogout = useCallback(async () => {
    await courierLogout().catch(() => undefined);
    setView("login");
  }, []);

  if (view === "login") {
    return (
      <div className="courier-login">
        <h1>{t("courier.loginTitle")}</h1>
        <p className="muted">{t("courier.loginSub")}</p>
        <p className="muted small">{t("courier.roleHint")}</p>
        <form onSubmit={handleLogin} className="courier-login-form">
          <Field label={t("customer.phone")} required>
            <Input
              id="username"
              name="username"
              type="text"
              autoComplete="username"
              placeholder="sofra.courier"
              required
              value={username}
              onChange={(e: React.ChangeEvent<HTMLInputElement>) =>
                setUsername(e.target.value)
              }
            />
          </Field>
          <Field label={t("customer.fullName")} required>
            <Input
              id="password"
              name="password"
              type="password"
              autoComplete="current-password"
              placeholder={t("courier.loginSub")}
              required
              value={password}
              onChange={(e: React.ChangeEvent<HTMLInputElement>) =>
                setPassword(e.target.value)
              }
            />
          </Field>
          {loginError && <div className="error-text">{loginError}</div>}
          <Button
            variant="primary"
            block
            loading={busy}
            disabled={busy || !username || !password}
          >
            {t("customer.save")}
          </Button>
        </form>
      </div>
    );
  }

  return (
    <div className="courier-dashboard">
      <h1>{t("courier.dashboardTitle")}</h1>
      <p className="muted">{t("courier.dashboardSub")}</p>
      <Button variant="ghost" size="sm" onClick={handleLogout}>
        {t("nav.signOut")}
      </Button>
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
      <TabPanel id="deliveries" baseId="courier-nav" hidden={tab !== "deliveries"}>
        <DeliveriesPanel t={t} />
      </TabPanel>
      <TabPanel id="offers" baseId="courier-nav" hidden={tab !== "offers"}>
        <OffersPanel t={t} />
      </TabPanel>
      <TabPanel id="tracking" baseId="courier-nav" hidden={tab !== "tracking"}>
        <TrackingPanel t={t} />
      </TabPanel>
      <TabPanel id="wallet" baseId="courier-nav" hidden={tab !== "wallet"}>
        <WalletPanel t={t} />
      </TabPanel>
    </div>
  );
}

type DeliveriesPanelProps = { t: Translate };

function DeliveriesPanel({ t }: DeliveriesPanelProps) {
  const [data, setData] = useState<CourierDelivery[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      setBusy(true);
      try {
        const data = await courierDeliveries(20);
        if (!cancelled) setData(data);
      } catch (caught) {
        if (!cancelled) {
          setError(
            caught instanceof CourierApiError ? caught.message : t("courier.errorNetwork"),
          );
        }
      } finally {
        if (!cancelled) setBusy(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [t]);

  if (busy) return <Spinner />;
  if (error) return <ErrorState message={error} />;
  if (!data || data.length === 0)
    return <EmptyState title={t("courier.noDeliveries")} />;

  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>{t("customer.colOrder")}</th>
            <th>{t("customer.colStatus")}</th>
            <th>{t("orders.customer")}</th>
            <th>{t("courier.offerTotal")}</th>
            <th>{t("courier.offerAddress")}</th>
          </tr>
        </thead>
        <tbody>
          {data.map((d) => (
            <tr key={d.order_id}>
              <td>{d.order_id}</td>
              <td>
                <span className="status-badge">{d.state}</span>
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

type OffersPanelProps = { t: Translate };

function OffersPanel({ t }: OffersPanelProps) {
  const [data, setData] = useState<CourierOffer[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [accepting, setAccepting] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      setBusy(true);
      try {
        const data = await courierOffers(20);
        if (!cancelled) setData(data);
      } catch (caught) {
        if (!cancelled) {
          setError(
            caught instanceof CourierApiError ? caught.message : t("courier.errorNetwork"),
          );
        }
      } finally {
        if (!cancelled) setBusy(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [t]);

  const handleAccept = async (offerId: string) => {
    setAccepting(offerId);
    try {
      await acceptOffer(offerId);
      setData((prev) =>
        prev?.filter((o) => o.id !== offerId) ?? [],
      );
    } catch (caught) {
      setError(
        caught instanceof CourierApiError ? caught.message : t("courier.errorNetwork"),
      );
    } finally {
      setAccepting(null);
    }
  };

  const handleReject = async (offerId: string) => {
    try {
      await rejectOffer(offerId);
      setData((prev) =>
        prev?.filter((o) => o.id !== offerId) ?? [],
      );
    } catch (caught) {
      setError(
        caught instanceof CourierApiError ? caught.message : t("courier.errorNetwork"),
      );
    }
  };

  if (busy) return <Spinner />;
  if (error) return <ErrorState message={error} />;
  if (!data || data.length === 0)
    return <EmptyState title={t("courier.noOffers")} />;

  return (
    <div className="offers-grid">
      {data.map((offer) => (
        <Card key={offer.id}>
          <CardHead title={t("customer.colOrder")} subtitle={offer.id} />
          <CardBody>
            <div className="cluster-between">
              <span>{t("courier.offerItems")}</span>
              <span className="num" dir="ltr">{offer.item_count}</span>
            </div>
            <div className="cluster-between">
              <span>{t("courier.offerTotal")}</span>
              <span className="num" dir="ltr">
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
                <span dir="ltr">{offer.expires_at}</span>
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

type TrackingPanelProps = { t: Translate };

function TrackingPanel({ t }: TrackingPanelProps) {
  const [data, setData] = useState<CourierDelivery | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [orderId, setOrderId] = useState("");

  const handleLoad = async () => {
    if (!orderId) return;
    setBusy(true);
    try {
      setData(await courierDelivery(orderId));
    } catch (caught) {
      setError(
        caught instanceof CourierApiError ? caught.message : t("courier.errorNetwork"),
      );
    } finally {
      setBusy(false);
    }
  };

  if (busy) return <Spinner />;
  if (error) return <ErrorState message={error} />;

  return (
    <div className="tracking-panel">
      <Field label={t("customer.colOrder")} required>
        <Input
          id="orderId"
          type="text"
          placeholder="أدخل رقم الطلب"
          value={orderId}
          onChange={(e: React.ChangeEvent<HTMLInputElement>) =>
            setOrderId(e.target.value)
          }
        />
      </Field>
      <Button variant="primary" onClick={handleLoad} disabled={!orderId || busy}>
        {t("orders.trackCourier")}
      </Button>
      {data && (
        <Card>
          <CardHead title={t("customer.colOrder")} subtitle={data.order_id} />
          <CardBody>
            <div className="cluster-between">
              <span>{t("customer.colStatus")}</span>
              <span className="status-badge">{data.state}</span>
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
                <span className="num" dir="ltr">
                  {formatPrice(data.total, data.currency ?? "JOD")}
                </span>
              </div>
            )}
            {data.remaining_distance_m != null && (
              <div className="cluster-between">
                <span>المسافة المتبقية</span>
                <span dir="ltr">{data.remaining_distance_m} م</span>
              </div>
            )}
            {data.estimated_minutes_remaining != null && (
              <div className="cluster-between">
                <span>الوقت المقدر</span>
                <span dir="ltr">{data.estimated_minutes_remaining} دقيقة</span>
              </div>
            )}
          </CardBody>
        </Card>
      )}
    </div>
  );
}

type WalletPanelProps = { t: Translate };

function WalletPanel({ t }: WalletPanelProps) {
  const [data, setData] = useState<CourierWallet | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      setBusy(true);
      try {
        const data = await courierWallet(100);
        if (!cancelled) setData(data);
      } catch (caught) {
        if (!cancelled) {
          setError(
            caught instanceof CourierApiError ? caught.message : t("courier.errorNetwork"),
          );
        }
      } finally {
        if (!cancelled) setBusy(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [t]);

  if (busy) return <Spinner />;
  if (error) return <ErrorState message={error} />;
  if (!data) return <EmptyState title={t("courier.walletBalance")} />;

  return (
    <div className="wallet-panel">
      <Card>
        <CardHead title={t("courier.walletBalance")} />
        <CardBody>
          {data.blocked && (
            <div className="alert alert-warning">
              {t("courier.walletBlocked")}
            </div>
          )}
          <div className="cluster-between">
            <span>{t("courier.walletCollected")}</span>
            <span className="num" dir="ltr">
              {formatPrice(data.limit, data.currency)}
            </span>
          </div>
          <div className="cluster-between">
            <span>{t("courier.walletSettled")}</span>
            <span className="num" dir="ltr">
              {formatPrice(data.release_threshold, data.currency)}
            </span>
          </div>
        </CardBody>
      </Card>
      <h3>{t("orders.items")}</h3>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>{t("customer.colOrder")}</th>
              <th>{t("customer.colStatus")}</th>
              <th>{t("courier.walletCollected")}</th>
              <th>{t("customer.colDate")}</th>
            </tr>
          </thead>
          <tbody>
            {data.transactions.map((tx) => (
              <tr key={tx.id}>
                <td>{tx.order_id ?? "—"}</td>
                <td>
                  {tx.direction === "collected"
                    ? t("courier.walletCollected")
                    : t("courier.walletSettled")}
                </td>
                <td className="num" dir="ltr">{formatPrice(tx.amount, tx.currency)}</td>
                <td>{tx.occurred_at}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
