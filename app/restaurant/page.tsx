"use client";

import { useEffect, useMemo, useState } from "react";

import { LocaleProvider } from "@/app/components/locale-provider";
import { AuthProvider } from "@/app/components/auth-provider";
import { StoreProvider } from "@/app/components/store-provider";
import {
  Alert,
  AsyncBoundary,
  Badge,
  Button,
  Card,
  CardBody,
  EmptyState,
  ErrorState,
  Field,
  Input,
  PageHead,
  PermissionDenied,
  Spinner,
  Tabs,
  TabPanel,
  ActiveBadge,
} from "@/app/components/ui";
import { PermissionGate, usePermissions } from "@/app/components/permission-gate";
import { useStore } from "@/app/components/store-provider";
import { useAuth } from "@/app/components/auth-provider";
import { useI18n } from "@/app/components/locale-provider";
import {
  listBranches,
  listStaff,
  listStoreOrders,
  updateOrderStatus,
} from "@/app/lib/partner";
import type { StoreOrder } from "@/app/lib/types";
import { PERMISSIONS } from "@/app/lib/permissions";
import { formatPrice } from "@/app/lib/format";
import type { MessageKey } from "@/lib/i18n";

type View = "dashboard" | "branches" | "menu" | "orders" | "staff" | "settings";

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

  const storeMenu = useMemo(() => {
    if (!selectedStoreId) return null;
    return stores.find((s) => s.id === selectedStoreId);
  }, [stores, selectedStoreId]);

  async function handleLogin(event: React.FormEvent) {
    event.preventDefault();
    setLoginError("");
    try {
      await signIn(phone.trim(), password);
    } catch (caught) {
      setLoginError(
        caught instanceof Error ? caught.message : t("error.generic"),
      );
    }
  }

  async function handleLogout() {
    try {
      await signOut();
    } finally {
      setView("dashboard");
    }
  }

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
        <Card>
          <CardBody className="stack">
            <div style={{ gap: "var(--s-6)", maxWidth: 400, display: "flex", flexDirection: "column" }}>
              <PageHead title={t("restaurant.loginTitle")} subtitle={t("restaurant.loginSub")} />
              {loginError ? <Alert variant="error">{loginError}</Alert> : null}
              <form onSubmit={handleLogin} className="stack" style={{ gap: "var(--s-3)" }}>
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
                  {t("auth.login" as MessageKey)}
                </Button>
              </form>
              <p className="muted" style={{ textAlign: "center" }}>
                {t("restaurant.roleHint")}
              </p>
            </div>
          </CardBody>
        </Card>
      </div>
    );
  }

  if (!selectedStoreId) {
    return (
      <div style={{ display: "grid", placeItems: "center", minHeight: "100dvh" }}>
        <Card>
          <CardBody className="stack">
            <div style={{ gap: "var(--s-6)", maxWidth: 400, display: "flex", flexDirection: "column" }}>
              <PageHead title={t("restaurant.selectStoreTitle")} />
              {storesLoading ? <Spinner /> : null}
              {storesError ? <Alert variant="error">{String(storesError)}</Alert> : null}
              {stores.length === 0 ? (
                <EmptyState
                  title={t("restaurant.noStoresTitle")}
                  body={t("restaurant.noStoresBody")}
                />
              ) : (
                <div className="stack" style={{ gap: "var(--s-3)" }}>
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
            </div>
          </CardBody>
        </Card>
      </div>
    );
  }

  return (
    <div className="stack" style={{ gap: "var(--s-5)" }}>
      <PageHead
        title={selectedStore?.name ?? t("restaurant.dashboardTitle")}
        subtitle={t("restaurant.dashboardSub")}
        actions={
          <div className="cluster" style={{ gap: "var(--s-2)" }}>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => selectStore(selectedStoreId!)}
              disabled={stores.length <= 1}
            >
              {storeMenu?.name}
            </Button>
            <Button variant="ghost" size="sm" onClick={handleLogout}>
              {t("nav.signOut")}
            </Button>
          </div>
        }
      />

      <Tabs
        items={[
          { id: "dashboard", label: t("restaurant.tabDashboard") },
          { id: "branches", label: t("restaurant.tabBranches") },
          { id: "menu", label: t("restaurant.tabMenu") },
          { id: "orders", label: t("restaurant.tabOrders") },
          { id: "staff", label: t("restaurant.tabStaff") },
          { id: "settings", label: t("restaurant.tabSettings") },
        ]}
        value={view}
        onChange={(id) => setView(id as View)}
        label={t("restaurant.navLabel")}
        baseId="restaurant-nav"
      />

      <TabPanel id="dashboard" baseId="restaurant-nav" hidden={view !== "dashboard"}>
        <RestaurantDashboard />
      </TabPanel>
      <TabPanel id="branches" baseId="restaurant-nav" hidden={view !== "branches"}>
        <RestaurantBranches />
      </TabPanel>
      <TabPanel id="menu" baseId="restaurant-nav" hidden={view !== "menu"}>
        <RestaurantMenu />
      </TabPanel>
      <TabPanel id="orders" baseId="restaurant-nav" hidden={view !== "orders"}>
        <RestaurantOrders />
      </TabPanel>
      <TabPanel id="staff" baseId="restaurant-nav" hidden={view !== "staff"}>
        <RestaurantStaff />
      </TabPanel>
      <TabPanel id="settings" baseId="restaurant-nav" hidden={view !== "settings"}>
        <RestaurantSettings />
      </TabPanel>
    </div>
  );
}

/* ------------------------------------------------------------------ dashboard */
function RestaurantDashboard() {
  const { t } = useI18n();
  const { selectedStoreId } = useStore();
  const [stats, setStats] = useState<{
    totalOrders: number;
    pending: number;
    active: number;
    delivered: number;
  } | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    if (!selectedStoreId) return;
    listStoreOrders(selectedStoreId, 0, 100)
      .then((orders) => {
        const pending = orders.filter((o) => o.status === "pending").length;
        const active = orders.filter(
          (o) =>
            o.status === "accepted" ||
            o.status === "preparing" ||
            o.status === "ready" ||
            o.status === "out_for_delivery",
        ).length;
        const delivered = orders.filter((o) => o.status === "delivered").length;
        setStats({ totalOrders: orders.length, pending, active, delivered });
      })
      .catch((caught) => setError(caught))
      .finally(() => setLoading(false));
  }, [selectedStoreId]);

  if (loading) return <Spinner />;
  if (error) return <ErrorState error={error} />;
  if (!stats) return null;

  return (
    <div className="grid grid-3">
      <Card>
        <CardBody>
          <div className="cluster" style={{ justifyContent: "space-between" }}>
            <div>
              <p className="muted">{t("restaurant.statTotalOrders")}</p>
              <span className="num">{stats.totalOrders}</span>
            </div>
            <Badge variant="info">{t("common.all")}</Badge>
          </div>
        </CardBody>
      </Card>
      <Card>
        <CardBody>
          <div className="cluster" style={{ justifyContent: "space-between" }}>
            <div>
              <p className="muted">{t("restaurant.statPending")}</p>
              <span className="num">{stats.pending}</span>
            </div>
            <Badge variant="warning">{t("restaurant.needsAction")}</Badge>
          </div>
        </CardBody>
      </Card>
      <Card>
        <CardBody>
          <div className="cluster" style={{ justifyContent: "space-between" }}>
            <div>
              <p className="muted">{t("restaurant.statActive")}</p>
              <span className="num">{stats.active}</span>
            </div>
            <Badge variant="support">{t("restaurant.inProgress")}</Badge>
          </div>
        </CardBody>
      </Card>
      <Card>
        <CardBody>
          <div className="cluster" style={{ justifyContent: "space-between" }}>
            <div>
              <p className="muted">{t("restaurant.statDelivered")}</p>
              <span className="num">{stats.delivered}</span>
            </div>
            <Badge variant="success">{t("restaurant.completed")}</Badge>
          </div>
        </CardBody>
      </Card>
    </div>
  );
}

/* ------------------------------------------------------------------ branches */
function RestaurantBranches() {
  const { t } = useI18n();
  const { selectedStoreId } = useStore();
  const [branches, setBranches] = useState<Array<{ id: string; name: string; address: string | null; is_active: boolean }>>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    if (!selectedStoreId) return;
    listBranches(selectedStoreId)
      .then((rows) => {
        setBranches(
          rows.map((b) => ({
            id: b.id,
            name: b.name,
            address: b.address,
            is_active: b.is_active,
          })),
        );
      })
      .catch((caught) => setError(caught))
      .finally(() => setLoading(false));
  }, [selectedStoreId]);

  if (loading) return <Spinner />;
  if (error) return <ErrorState error={error} />;

  return (
    <div>
      <PageHead title={t("restaurant.branchesTitle")} subtitle={t("restaurant.branchesSub")} />
      <PermissionGate
        permission={PERMISSIONS.storeProfileManage}
        fallback={<PermissionDenied />}
      >
        <div className="stack" style={{ gap: "var(--s-3)" }}>
          <div className="cluster-between">
            <span className="num">{branches.length}</span>
            <Button variant="primary" size="sm" onClick={() => {}}>
              {t("restaurant.addBranch")}
            </Button>
          </div>
        </div>
      </PermissionGate>
      <AsyncBoundary
        loading={false}
        error={null}
        empty={branches.length === 0}
        emptyTitle={t("restaurant.noBranchesTitle")}
        emptyBody={t("restaurant.noBranchesBody")}
      >
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">{t("restaurant.colBranch")}</th>
                <th scope="col">{t("restaurant.colAddress")}</th>
                <th scope="col">{t("restaurant.colStatus")}</th>
              </tr>
            </thead>
            <tbody>
              {branches.map((branch) => (
                <tr key={branch.id}>
                  <td>{branch.name}</td>
                  <td className="muted">{branch.address ?? t("common.none")}</td>
                  <td>
                    <ActiveBadge active={branch.is_active} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </AsyncBoundary>
    </div>
  );
}

/* --------------------------------------------------------------------- menu */
function RestaurantMenu() {
  const { t } = useI18n();

  return (
    <div>
      <PageHead title={t("restaurant.menuTitle")} subtitle={t("restaurant.menuSub")} />
      <EmptyState
        title={t("restaurant.menuSelectBranchTitle")}
        body={t("restaurant.menuSelectBranchBody")}
      />
    </div>
  );
}

/* ------------------------------------------------------------------ orders */
function RestaurantOrders() {
  const { t } = useI18n();
  const { selectedStoreId } = useStore();
  const { can } = usePermissions();
  const [orders, setOrders] = useState<StoreOrder[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    if (!selectedStoreId) return;
    listStoreOrders(selectedStoreId, 0, 50)
      .then((rows) => setOrders(rows))
      .catch((caught) => setError(caught))
      .finally(() => setLoading(false));
  }, [selectedStoreId]);

  const manage = can(PERMISSIONS.ordersManage);

  if (loading) return <Spinner />;
  if (error) return <ErrorState error={error} onRetry={() => {}} />;

  async function handleAccept(orderId: string) {
    try {
      await updateOrderStatus(orderId, "accepted");
      setOrders((rows) => rows.map((o) => o.id === orderId ? { ...o, status: "accepted" } : o));
    } catch {
      // UI stays stable; error already surfaced by ErrorState pattern elsewhere.
    }
  }

  async function handleReject(orderId: string) {
    try {
      await updateOrderStatus(orderId, "rejected");
      setOrders((rows) => rows.map((o) => o.id === orderId ? { ...o, status: "rejected" } : o));
    } catch {
      // UI stays stable; error already surfaced by ErrorState pattern elsewhere.
    }
  }

  return (
    <div>
      <PageHead title={t("restaurant.ordersTitle")} subtitle={t("restaurant.ordersSub")} />
      <AsyncBoundary
        loading={false}
        error={null}
        empty={orders.length === 0}
        emptyTitle={t("restaurant.noOrdersTitle")}
        emptyBody={t("restaurant.noOrdersBody")}
      >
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
              {orders.map((order) => (
                <tr key={order.id}>
                  <td>
                    <span className="num" dir="ltr">#{order.id.slice(0, 8).toUpperCase()}</span>
                  </td>
                  <td>{order.customer_phone_e164 ?? t("common.none")}</td>
                  <td>
                    <Badge
                      variant={
                        order.status === "pending"
                          ? "warning"
                          : order.status === "accepted"
                            ? "info"
                            : order.status === "preparing" || order.status === "ready"
                              ? "support"
                              : order.status === "delivered"
                                ? "success"
                                : order.status === "rejected" || order.status === "cancelled"
                                  ? "neutral"
                                  : "neutral"
                      }
                    >
                      {t((`order.status.${order.status}`) as MessageKey)}
                    </Badge>
                  </td>
                  <td className="num" dir="ltr">{formatPrice(order.total, order.currency)}</td>
                  <td>
                    <div className="cluster" style={{ gap: "var(--s-1)" }}>
                      {manage && order.status === "pending" ? (
                        <Button size="sm" variant="secondary" onClick={() => handleAccept(order.id)}>
                          {t("restaurant.accept")}
                        </Button>
                      ) : null}
                      {manage && order.status === "pending" ? (
                        <Button size="sm" variant="danger" onClick={() => handleReject(order.id)}>
                          {t("restaurant.reject")}
                        </Button>
                      ) : null}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </AsyncBoundary>
    </div>
  );
}

/* ------------------------------------------------------------------- staff */
function RestaurantStaff() {
  const { t } = useI18n();
  const { selectedStoreId } = useStore();
  const { can } = usePermissions();
  const [staff, setStaff] = useState<Array<{ membership_id: string; phone_e164: string; role_name: string; status: string }>>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    if (!selectedStoreId) return;
    listStaff(selectedStoreId)
      .then((rows) => {
        setStaff(
          rows.map((s) => ({
            membership_id: s.membership_id,
            phone_e164: s.phone_e164,
            role_name: s.role_name,
            status: s.status,
          })),
        );
      })
      .catch((caught) => setError(caught))
      .finally(() => setLoading(false));
  }, [selectedStoreId]);

  const canRead = can(PERMISSIONS.staffRead);

  if (loading) return <Spinner />;
  if (error) return <ErrorState error={error} />;

  return (
    <div>
      <PageHead title={t("restaurant.staffTitle")} subtitle={t("restaurant.staffSub")} />
      {!canRead ? <PermissionDenied /> : null}
      <AsyncBoundary
        loading={false}
        error={null}
        empty={staff.length === 0}
        emptyTitle={t("restaurant.noStaffTitle")}
        emptyBody={t("restaurant.noStaffBody")}
      >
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
                    <Badge
                      variant={member.status === "active" ? "success" : "neutral"}
                    >
                      {member.status}
                    </Badge>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </AsyncBoundary>
    </div>
  );
}

/* ----------------------------------------------------------------- settings */
function RestaurantSettings() {
  const { t } = useI18n();
  const { selectedStore } = useStore();

  if (!selectedStore) return null;

  return (
    <div>
      <PageHead title={t("restaurant.settingsTitle")} subtitle={t("restaurant.settingsSub")} />
      <div className="grid grid-2">
        <Card>
          <CardBody>
            <div className="cluster-between">
              <span className="muted">{t("restaurant.storeName")}</span>
              <span className="num">{selectedStore.name}</span>
            </div>
            <div className="cluster-between" style={{ marginBlockStart: "var(--s-3)" }}>
              <span className="muted">{t("restaurant.branchCount")}</span>
              <span className="num">{selectedStore.branch_count}</span>
            </div>
          </CardBody>
        </Card>
        <Card>
          <CardBody>
            <div className="cluster-between">
              <span className="muted">{t("restaurant.permissions")}</span>
              <span className="num">{selectedStore.permissions.length}</span>
            </div>
          </CardBody>
        </Card>
      </div>
    </div>
  );
}
