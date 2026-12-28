"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { LocaleProvider } from "@/app/components/locale-provider";
import { CookieAuthProvider, useCookieAuth } from "@/app/components/cookie-auth-provider";
import {
  Alert,
  AsyncBoundary,
  Badge,
  Button,
  Card,
  CardBody,
  CardHead,
  EmptyState,
  ErrorState,
  Field,
  Input,
  PageHead,
  Spinner,
  Tabs,
  TabPanel,
  ActiveBadge,
} from "@/app/components/ui";
import { useI18n } from "@/app/components/locale-provider";
import {
  fetchBranches,
  fetchBranchMenu,
  searchCatalog,
} from "@/app/lib/catalog";
import { useCart } from "@/app/lib/cart";
import { createOrder, fetchQuote, type OrderDraft } from "@/app/lib/orders";
import { STATUS_TONES } from "@/app/lib/order-status";
import { fetchAllOrders, updateMyProfile, fetchLoyaltyAccount } from "@/app/lib/account";
import type { MessageKey } from "@/lib/i18n";
import { formatPrice } from "@/app/lib/format";
import type { Branch, PublicMenu, CustomerOrder, PublicItem, SearchResult } from "@/app/lib/types";

type View = "branches" | "menu" | "cart" | "orders" | "account";

export default function CustomerPage() {
  return (
    <LocaleProvider>
      <CookieAuthProvider>
        <CustomerPageBody />
      </CookieAuthProvider>
    </LocaleProvider>
  );
}

function CustomerPageBody() {
  const { t } = useI18n();
  const { status, user, signIn, signOut, reloadUser } = useCookieAuth();
  const {
    lines,
    count,
    subtotal,
    currency,
    branchId,
    branchName,
    hydrated,
    add,
    setQuantity,
    remove,
    clear,
    location,
  } = useCart();

  const [phone, setPhone] = useState("");
  const [password, setPassword] = useState("");
  const [loginError, setLoginError] = useState("");
  const [view, setView] = useState<View>("branches");
  const [selectedBranch, setSelectedBranch] = useState<Branch | null>(null);
  const [menu, setMenu] = useState<PublicMenu[] | null>(null);
  const [menuLoading, setMenuLoading] = useState(false);
  const [menuError, setMenuError] = useState<unknown>(null);
  const [orders, setOrders] = useState<CustomerOrder[]>([]);
  const [ordersLoading, setOrdersLoading] = useState(true);
  const [ordersError, setOrdersError] = useState<unknown>(null);
  const [checkoutLoading, setCheckoutLoading] = useState(false);
  const [checkoutError, setCheckoutError] = useState("");
  const [deliveryAddress, setDeliveryAddress] = useState("");
  const [profileName, setProfileName] = useState("");
  const [profileSaving, setProfileSaving] = useState(false);
  const [profileNotice, setProfileNotice] = useState<{
    variant: "error" | "success";
    text: string;
  } | null>(null);
  const [loyalty, setLoyalty] = useState<{ points_balance: number; tier: { key: string; name: string } | null } | null>(null);

  async function handleLogin(event: React.FormEvent) {
    event.preventDefault();
    setLoginError("");
    try {
      await signIn(phone.trim(), password);
    } catch (caught) {
      setLoginError(caught instanceof Error ? caught.message : t("error.generic"));
    }
  }

  async function handleLogout() {
    try {
      await signOut();
    } finally {
      // Wipe per-customer state so a different customer signing in on the same
      // device never sees the previous customer's orders, loyalty or profile.
      setView("branches");
      setSelectedBranch(null);
      setMenu(null);
      setMenuError(null);
      setOrders([]);
      setOrdersLoading(true);
      setOrdersError(null);
      setLoyalty(null);
      setProfileName("");
      setProfileNotice(null);
      setDeliveryAddress("");
      setCheckoutError("");
      setLoginError("");
      setPassword("");
      clear();
    }
  }

  async function loadMenu(branchId: string) {
    setMenuLoading(true);
    setMenuError(null);
    try {
      const menuData = await fetchBranchMenu(branchId);
      setMenu(menuData);
    } catch (caught) {
      setMenuError(caught instanceof Error ? caught.message : t("error.generic"));
    } finally {
      setMenuLoading(false);
    }
  }

  const loadOrders = useCallback(async () => {
    setOrdersLoading(true);
    setOrdersError(null);
    try {
      const all = await fetchAllOrders();
      setOrders(all);
    } catch (caught) {
      setOrdersError(caught instanceof Error ? caught.message : t("error.generic"));
    } finally {
      setOrdersLoading(false);
    }
  }, [t]);

  const loadLoyalty = useCallback(async () => {
    try {
      const acct = await fetchLoyaltyAccount();
      setLoyalty({ points_balance: acct.points_balance, tier: acct.tier });
    } catch {
      // Loyalty is optional; silence failures.
    }
  }, []);

  useEffect(() => {
    if (status !== "authenticated") return;

    void Promise.resolve().then(() => {
      loadOrders();
      loadLoyalty();
    });
  }, [status, loadOrders, loadLoyalty]);

  function handleAddItem(item: PublicItem) {
    if (!selectedBranch || !item.is_available) return;
    const result = add(
      {
        branchId: selectedBranch.id,
        branchName: selectedBranch.name,
        branchAddress: selectedBranch.address,
        itemId: item.id,
        itemName: item.name,
        price: item.price,
        currency: item.currency,
        isTestData: item.is_test_data,
      },
      1,
    );
    if (!result.ok) {
      setCheckoutError(
        result.reason === "branch"
          ? t("cart.errorDifferentBranch")
          : result.reason === "currency"
            ? t("cart.errorDifferentCurrency")
            : t("cart.errorUnavailable"),
      );
    } else {
      setCheckoutError("");
      setView("cart");
    }
  }

  async function handleCheckout() {
    if (!branchId || lines.length === 0) return;
    if (!location) {
      setCheckoutError(t("customer.locationRequired"));
      return;
    }
    setCheckoutLoading(true);
    setCheckoutError("");
    try {
      const draft: OrderDraft = {
        branch_id: branchId,
        items: lines.map((l) => ({ item_id: l.itemId, quantity: l.quantity })),
        delivery_address: deliveryAddress,
        latitude: location.latitude,
        longitude: location.longitude,
      };
      // Confirm against the server-computed total (delivery fee included), not
      // the client subtotal, so the total guard doesn't reject a valid order.
      const quote = await fetchQuote(draft);
      await createOrder(draft, `sofra-${Date.now()}`, quote.total);
      setCheckoutError("");
      clear();
      setView("orders");
      void loadOrders();
    } catch (caught) {
      setCheckoutError(caught instanceof Error ? caught.message : t("error.generic"));
    } finally {
      setCheckoutLoading(false);
    }
  }

  async function handleSaveProfile() {
    setProfileSaving(true);
    setProfileNotice(null);
    try {
      await updateMyProfile(profileName);
      await reloadUser();
      setProfileNotice({ variant: "success", text: t("common.saved") });
    } catch (caught) {
      setProfileNotice({
        variant: "error",
        text: caught instanceof Error ? caught.message : t("error.generic"),
      });
    } finally {
      setProfileSaving(false);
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
              <PageHead title={t("customer.loginTitle")} subtitle={t("customer.loginSub")} />
              {loginError ? <Alert variant="error">{loginError}</Alert> : null}
              <form onSubmit={handleLogin} className="stack" style={{ gap: "var(--s-3)" }}>
                <Field label={t("auth.phone")} htmlFor="customer-phone" required>
                  <Input
                    id="customer-phone"
                    inputMode="tel"
                    autoComplete="tel"
                    placeholder="+962 7X XXX XXXX"
                    value={phone}
                    onChange={(e) => setPhone(e.target.value)}
                    required
                    dir="ltr"
                  />
                </Field>
                <Field label={t("auth.password")} htmlFor="customer-password" required>
                  <Input
                    id="customer-password"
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
                {t("customer.guestHint")}
              </p>
            </div>
          </CardBody>
        </Card>
      </div>
    );
  }

  return (
    <div className="stack" style={{ gap: "var(--s-5)" }}>
      <PageHead
        title={t("customer.appTitle")}
        subtitle={t("customer.appSub")}
        actions={
          <div className="cluster" style={{ gap: "var(--s-2)" }}>
            {count > 0 ? <Badge variant="support">{count}</Badge> : null}
            <Button variant="ghost" size="sm" onClick={handleLogout}>
              {t("nav.signOut")}
            </Button>
          </div>
        }
      />

      <Tabs
        items={[
          { id: "branches", label: t("customer.tabBrowse") },
          { id: "cart", label: t("customer.tabCart") },
          { id: "orders", label: t("customer.tabOrders") },
          { id: "account", label: t("customer.tabAccount") },
        ]}
        value={view}
        onChange={(id) => setView(id as View)}
        label={t("customer.navLabel")}
        baseId="customer-nav"
      />

      <TabPanel id="branches" baseId="customer-nav" hidden={view !== "branches"}>
        <CustomerBranches
          t={t}
          onSelectBranch={async (branch: Branch) => {
            setSelectedBranch(branch);
            setMenu(null);
            await loadMenu(branch.id);
            setView("menu");
          }}
        />
      </TabPanel>
      <TabPanel id="menu" baseId="customer-nav" hidden={view !== "menu"}>
        {selectedBranch ? (
          <CustomerMenu
            t={t}
            branch={selectedBranch}
            menu={menu}
            menuLoading={menuLoading}
            menuError={menuError}
            onRetryMenu={() => void loadMenu(selectedBranch.id)}
            onAddItem={handleAddItem}
            onBack={() => {
              setSelectedBranch(null);
              setMenu(null);
              setView("branches");
            }}
          />
        ) : (
          <div style={{ display: "grid", placeItems: "center", minHeight: "400px" }}>
            <Spinner />
          </div>
        )}
      </TabPanel>
      <TabPanel id="cart" baseId="customer-nav" hidden={view !== "cart"}>
        <CustomerCart
          t={t}
          lines={lines}
          subtotal={subtotal}
          currency={currency}
          branchName={branchName}
          hydrated={hydrated}
          onSetQuantity={setQuantity}
          onRemove={remove}
          onCheckout={handleCheckout}
          checkoutLoading={checkoutLoading}
          checkoutError={checkoutError}
          deliveryAddress={deliveryAddress}
          setDeliveryAddress={setDeliveryAddress}
        />
      </TabPanel>
      <TabPanel id="orders" baseId="customer-nav" hidden={view !== "orders"}>
        <CustomerOrders
          t={t}
          orders={orders}
          loading={ordersLoading}
          error={ordersError}
          onReload={loadOrders}
        />
      </TabPanel>
      <TabPanel id="account" baseId="customer-nav" hidden={view !== "account"}>
        <CustomerAccount
          t={t}
          user={user}
          loyalty={loyalty}
          profileName={profileName}
          setProfileName={setProfileName}
          profileSaving={profileSaving}
          profileNotice={profileNotice}
          onSaveProfile={handleSaveProfile}
        />
      </TabPanel>
    </div>
  );
}

/* ---------------------------------------------------------------- branches */
function CustomerBranches({
  t,
  onSelectBranch,
}: {
  t: (key: MessageKey, params?: Record<string, string | number>) => string;
  onSelectBranch: (branch: Branch) => void;
}) {
  const [branches, setBranches] = useState<Branch[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [query, setQuery] = useState("");
  const [searchTerm, setSearchTerm] = useState<string | null>(null);
  const [searchResults, setSearchResults] = useState<SearchResult[] | null>(null);
  const [searchLoading, setSearchLoading] = useState(false);
  const [searchError, setSearchError] = useState<unknown>(null);
  const searchController = useRef<AbortController | null>(null);

  useEffect(() => {
    return () => {
      searchController.current?.abort();
    };
  }, []);

  const loadBranches = useCallback(async () => {
    try {
      const rows = await fetchBranches();
      setBranches(rows.filter((b) => b.is_active));
      setError(null);
    } catch (caught) {
      setError(caught);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    fetchBranches()
      .then((rows) => {
        if (!active) return;
        setBranches(rows.filter((b) => b.is_active));
        setError(null);
      })
      .catch((caught) => {
        if (active) setError(caught);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  function retryBranches() {
    setLoading(true);
    void loadBranches();
  }

  async function runSearch(queryText: string) {
    const trimmed = queryText.trim();
    searchController.current?.abort();
    if (!trimmed) {
      searchController.current = null;
      setSearchTerm(null);
      setSearchResults(null);
      setSearchError(null);
      setSearchLoading(false);
      return;
    }
    const controller = new AbortController();
    searchController.current = controller;
    setSearchTerm(trimmed);
    setSearchLoading(true);
    setSearchError(null);
    try {
      const response = await searchCatalog({ q: trimmed, limit: 24 }, controller.signal);
      if (controller.signal.aborted) return;
      setSearchResults(response.results);
    } catch (caught) {
      if (
        controller.signal.aborted ||
        (caught instanceof DOMException && caught.name === "AbortError")
      ) {
        return;
      }
      setSearchResults(null);
      setSearchError(caught);
    } finally {
      if (searchController.current === controller) {
        setSearchLoading(false);
      }
    }
  }

  function clearSearch() {
    searchController.current?.abort();
    searchController.current = null;
    setQuery("");
    setSearchTerm(null);
    setSearchResults(null);
    setSearchError(null);
    setSearchLoading(false);
  }

  if (loading) return <Spinner />;
  if (error) return <ErrorState error={error} onRetry={retryBranches} />;

  return (
    <div className="stack" style={{ gap: "var(--s-4)" }}>
      <PageHead title={t("customer.browseTitle")} subtitle={t("customer.browseSub")} />
      <Card>
        <CardBody>
          <form
            onSubmit={(event) => {
              event.preventDefault();
              void runSearch(query);
            }}
            className="cluster"
            style={{ gap: "var(--s-2)", alignItems: "flex-end", flexWrap: "wrap" }}
          >
            <div style={{ flex: "1 1 240px" }}>
              <Field label={t("customer.searchLabel")} htmlFor="customer-search">
                <Input
                  id="customer-search"
                  type="search"
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  placeholder={t("customer.searchPlaceholder")}
                />
              </Field>
            </div>
            <Button
              type="submit"
              variant="primary"
              disabled={searchLoading || query.trim() === ""}
            >
              {searchLoading ? t("common.loading") : t("customer.searchButton")}
            </Button>
            {searchTerm !== null ? (
              <Button variant="ghost" onClick={clearSearch}>
                {t("customer.searchClear")}
              </Button>
            ) : null}
          </form>
        </CardBody>
      </Card>
      {searchLoading ? <Spinner /> : null}
      {searchError ? (
        <Alert variant="error">
          {searchError instanceof Error ? searchError.message : t("error.generic")}
        </Alert>
      ) : null}
      {searchTerm !== null && !searchLoading && !searchError && searchResults !== null ? (
        <div className="stack" style={{ gap: "var(--s-3)" }}>
          <h2 style={{ fontSize: "1.125rem", margin: 0 }}>
            {t("customer.searchResults", { q: searchTerm })}
          </h2>
          {searchResults.length === 0 ? (
            <EmptyState title={t("customer.searchEmptyTitle")} body={t("customer.searchEmptyBody")} />
          ) : (
            <div className="grid grid-2">
              {searchResults.map((result) => {
                const branch = branches.find((b) => b.id === result.branch_id);
                return (
                  <Card key={`${result.branch_id}:${result.item_id}`}>
                    <CardBody>
                      <div className="cluster-between">
                        <span className="num">{result.item_name}</span>
                        <Badge variant={result.is_available ? "success" : "neutral"}>
                          {result.is_available ? t("common.available") : t("common.unavailable")}
                        </Badge>
                      </div>
                      <p className="muted">{result.branch_name}</p>
                      {result.description ? (
                        <p className="muted" style={{ fontSize: "0.875rem" }}>
                          {result.description}
                        </p>
                      ) : null}
                      <div className="cluster-between" style={{ marginBlockStart: "var(--s-3)" }}>
                        <span className="num" dir="ltr">
                          {formatPrice(result.price, result.currency)}
                        </span>
                      </div>
                      {!branch ? (
                        <p className="muted" style={{ fontSize: "0.875rem" }}>
                          {t("customer.searchUnavailable")}
                        </p>
                      ) : null}
                      <Button
                        variant="secondary"
                        size="sm"
                        block
                        disabled={!branch}
                        onClick={() => {
                          if (branch) onSelectBranch(branch);
                        }}
                      >
                        {t("customer.viewMenu")}
                      </Button>
                    </CardBody>
                  </Card>
                );
              })}
            </div>
          )}
        </div>
      ) : null}
      <AsyncBoundary
        loading={false}
        error={null}
        empty={branches.length === 0}
        emptyTitle={t("customer.noBranchesTitle")}
        emptyBody={t("customer.noBranchesBody")}
      >
        <div className="grid grid-2">
          {branches.map((branch) => (
            <Card key={branch.id}>
              <CardBody>
                <div className="cluster-between">
                  <span className="num">{branch.name}</span>
                  <ActiveBadge active={branch.is_active} />
                </div>
                {branch.address ? (
                  <p className="muted">{branch.address}</p>
                ) : null}
                <div className="cluster-between" style={{ marginBlockStart: "var(--s-3)" }}>
                  <span className="muted">{t("customer.deliveryFee")}</span>
                  <span className="num">{formatPrice(branch.delivery_fee ?? "0.000", "JOD")}</span>
                </div>
                <Button
                  variant="primary"
                  block
                  onClick={() => onSelectBranch(branch)}
                >
                  {t("customer.viewMenu")}
                </Button>
              </CardBody>
            </Card>
          ))}
        </div>
      </AsyncBoundary>
    </div>
  );
}

/* ------------------------------------------------------------------ menu */
function CustomerMenu({
  t,
  branch,
  menu,
  menuLoading,
  menuError,
  onRetryMenu,
  onAddItem,
  onBack,
}: {
  t: (key: MessageKey, params?: Record<string, string | number>) => string;
  branch: Branch;
  menu: PublicMenu[] | null;
  menuLoading: boolean;
  menuError: unknown;
  onRetryMenu: () => void;
  onAddItem: (item: PublicItem) => void;
  onBack: () => void;
}) {
  if (menuLoading) return <Spinner />;
  if (menuError) return <ErrorState error={menuError} onRetry={onRetryMenu} />;

  return (
    <div>
      <PageHead
        title={branch.name}
        subtitle={t("customer.menuSub")}
        actions={
          <Button variant="ghost" size="sm" onClick={onBack}>
            {t("common.back")}
          </Button>
        }
      />
      {menu === null || menu.length === 0 ? (
        <EmptyState title={t("customer.noMenuTitle")} body={t("customer.noMenuBody")} />
      ) : (
        <div className="stack" style={{ gap: "var(--s-4)" }}>
          {menu.flatMap((m) => m.categories).map((category) => (
            <Card key={category.id}>
              <CardBody>
                <CardHead title={category.name} />
                <div className="stack" style={{ gap: "var(--s-2)" }}>
                  {category.items.map((item: PublicItem) => (
                    <div key={item.id} className="stack" style={{ gap: "var(--s-2)", paddingBlock: "var(--s-2)", borderBottom: "1px solid var(--border-color)" }}>
                      <div className="cluster-between">
                        <div>
                          <span className="num">{item.name}</span>
                          <Badge
                            variant={item.is_available ? "success" : "neutral"}
                          >
                            {item.is_available ? t("common.available") : t("common.unavailable")}
                          </Badge>
                        </div>
                        <span className="num" dir="ltr">{formatPrice(item.price, item.currency)}</span>
                      </div>
                      {item.description ? (
                        <p className="muted" style={{ fontSize: "0.875rem" }}>
                          {item.description}
                        </p>
                      ) : null}
                      <Button
                        variant="secondary"
                        size="sm"
                        onClick={() => onAddItem(item)}
                        disabled={!item.is_available}
                      >
                        {t("customer.addToCart")}
                      </Button>
                    </div>
                  ))}
                </div>
              </CardBody>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ cart */
function CustomerCart({
  t,
  lines,
  subtotal,
  currency,
  branchName,
  hydrated,
  onSetQuantity,
  onRemove,
  onCheckout,
  checkoutLoading,
  checkoutError,
  deliveryAddress,
  setDeliveryAddress,
}: {
  t: (key: MessageKey, params?: Record<string, string | number>) => string;
  lines: Array<{
    branchId: string;
    branchName: string;
    branchAddress: string | null;
    itemId: string;
    itemName: string;
    price: string;
    currency: string;
    quantity: number;
    isTestData: boolean;
  }>;
  subtotal: number;
  currency: string | null;
  branchName: string | null;
  hydrated: boolean;
  onSetQuantity: (itemId: string, quantity: number) => void;
  onRemove: (itemId: string) => void;
  onCheckout: () => void;
  checkoutLoading: boolean;
  checkoutError: string;
  deliveryAddress: string;
  setDeliveryAddress: (addr: string) => void;
}) {
  if (!hydrated) return <Spinner />;
  if (lines.length === 0) {
    return (
      <div>
        <PageHead title={t("customer.cartTitle")} subtitle={t("customer.cartSub")} />
        <EmptyState title={t("customer.cartEmptyTitle")} body={t("customer.cartEmptyBody")} />
      </div>
    );
  }

  return (
    <div>
      <PageHead title={t("customer.cartTitle")} subtitle={t("customer.cartSub")} />
      <div className="stack" style={{ gap: "var(--s-4)" }}>
        <div className="cluster-between" style={{ paddingBlock: "var(--s-3)" }}>
          <span className="muted">{t("customer.branch")}</span>
          <span className="num">{branchName}</span>
        </div>
        <Field label={t("customer.deliveryAddress")} htmlFor="customer-delivery-address">
          <Input
            id="customer-delivery-address"
            value={deliveryAddress}
            onChange={(e) => setDeliveryAddress(e.target.value)}
          />
        </Field>
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">{t("customer.colItem")}</th>
                <th scope="col">{t("customer.colPrice")}</th>
                <th scope="col">{t("customer.colQty")}</th>
                <th scope="col">{t("customer.colTotal")}</th>
                <th scope="col">{t("customer.colActions")}</th>
              </tr>
            </thead>
            <tbody>
              {lines.map((line) => (
                <tr key={line.itemId}>
                  <td>{line.itemName}</td>
                  <td className="num" dir="ltr">{formatPrice(line.price, line.currency)}</td>
                  <td>
                    <div className="cluster" style={{ gap: "var(--s-1)" }}>
                      <Button variant="ghost" size="sm" onClick={() => onSetQuantity(line.itemId, line.quantity - 1)}>-</Button>
                      <span className="num">{line.quantity}</span>
                      <Button variant="ghost" size="sm" onClick={() => onSetQuantity(line.itemId, line.quantity + 1)}>+</Button>
                    </div>
                  </td>
                  <td className="num" dir="ltr">{formatPrice((Number(line.price) * line.quantity).toFixed(2), line.currency)}</td>
                  <td>
                    <Button variant="danger" size="sm" onClick={() => onRemove(line.itemId)}>
                      {t("common.remove")}
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="cluster-between" style={{ paddingBlock: "var(--s-3)", fontWeight: "600" }}>
          <span>{t("customer.subtotal")}</span>
          <span className="num" dir="ltr">{formatPrice(subtotal.toFixed(2), currency ?? "JOD")}</span>
        </div>
        {checkoutError ? <Alert variant="error">{checkoutError}</Alert> : null}
        <Button
          variant="primary"
          block
          onClick={onCheckout}
          disabled={checkoutLoading || !deliveryAddress}
        >
          {checkoutLoading ? t("common.saving") : t("customer.checkout")}
        </Button>
      </div>
    </div>
  );
}

/* ----------------------------------------------------------------- orders */
function CustomerOrders({
  t,
  orders,
  loading,
  error,
  onReload,
}: {
  t: (key: MessageKey, params?: Record<string, string | number>) => string;
  orders: CustomerOrder[];
  loading: boolean;
  error: unknown;
  onReload: () => void;
}) {
  if (loading) return <Spinner />;
  if (error) return <ErrorState error={error} onRetry={onReload} />;

  const toneToVariant = {
    open: "success",
    closed: "danger",
    accent: "support",
    neutral: "neutral",
  } as const;

  return (
    <div>
      <PageHead title={t("customer.ordersTitle")} subtitle={t("customer.ordersSub")} />
      <AsyncBoundary
        loading={false}
        error={null}
        empty={orders.length === 0}
        emptyTitle={t("customer.noOrdersTitle")}
        emptyBody={t("customer.noOrdersBody")}
      >
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">{t("customer.colOrder")}</th>
                <th scope="col">{t("customer.colStatus")}</th>
                <th scope="col">{t("customer.colTotal")}</th>
                <th scope="col">{t("customer.colDate")}</th>
              </tr>
            </thead>
            <tbody>
              {orders.map((order) => (
                <tr key={order.id}>
                  <td>
                    <span className="num" dir="ltr">#{order.id.slice(0, 8).toUpperCase()}</span>
                  </td>
                  <td>
                    <Badge
                      variant={
                        toneToVariant[STATUS_TONES[order.status] ?? "neutral"] ??
                        "neutral"
                      }
                    >
                      {t(`order.status.${order.status}` as MessageKey)}
                    </Badge>
                  </td>
                  <td className="num" dir="ltr">{formatPrice(order.total, order.currency)}</td>
                  <td className="muted" dir="ltr">{order.created_at.slice(0, 10)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </AsyncBoundary>
    </div>
  );
}

/* ---------------------------------------------------------------- account */
function CustomerAccount({
  t,
  user,
  loyalty,
  profileName,
  setProfileName,
  profileSaving,
  profileNotice,
  onSaveProfile,
}: {
  t: (key: MessageKey, params?: Record<string, string | number>) => string;
  user: { phone_e164: string; full_name?: string | null } | null | undefined;
  loyalty: { points_balance: number; tier: { key: string; name: string } | null } | null;
  profileName: string;
  setProfileName: (name: string) => void;
  profileSaving: boolean;
  profileNotice: { variant: "error" | "success"; text: string } | null;
  onSaveProfile: () => void;
}) {
  useEffect(() => {
    if (user?.full_name) setProfileName(user.full_name);
  }, [user, setProfileName]);

  return (
    <div>
      <PageHead title={t("customer.accountTitle")} subtitle={t("customer.accountSub")} />
      <div className="grid grid-2">
        <Card>
          <CardBody>
            <div className="cluster-between" style={{ paddingBlock: "var(--s-3)" }}>
              <span className="muted">{t("customer.phone")}</span>
              <span className="num" dir="ltr">{user?.phone_e164 ?? t("common.none")}</span>
            </div>
            <Field label={t("customer.fullName")} htmlFor="customer-profile-name">
              <Input
                id="customer-profile-name"
                value={profileName}
                onChange={(e) => setProfileName(e.target.value)}
              />
            </Field>
            {profileNotice ? (
              <Alert variant={profileNotice.variant}>{profileNotice.text}</Alert>
            ) : null}
            <Button
              variant="primary"
              block
              disabled={profileSaving}
              onClick={onSaveProfile}
            >
              {profileSaving ? t("common.saving") : t("customer.save")}
            </Button>
          </CardBody>
        </Card>
        <Card>
          <CardBody>
            <div className="cluster-between" style={{ paddingBlock: "var(--s-3)" }}>
              <span className="muted">{t("customer.points")}</span>
              <span className="num">{loyalty?.points_balance ?? 0}</span>
            </div>
            {loyalty?.tier ? (
              <div className="cluster-between" style={{ paddingBlock: "var(--s-3)" }}>
                <span className="muted">{t("customer.tier")}</span>
                <span className="num">{loyalty.tier.name}</span>
              </div>
            ) : null}
          </CardBody>
        </Card>
      </div>
    </div>
  );
}
