"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

import { useI18n } from "@/components/locale-provider";
import { usePermissions } from "@/components/permission-gate";
import { useStore } from "@/components/store-provider";
import {
  Alert,
  AsyncBoundary,
  Badge,
  Button,
  Card,
  CardBody,
  Field,
  Modal,
  Select,
  Tabs,
  Textarea,
} from "@/components/ui";
import { IconPin, IconRefresh, IconTruck } from "@/components/icons";
import {
  assignCourier,
  decideCancellation,
  getOrderTracking,
  listCouriers,
  listStoreOrders,
  requestCourier,
  updateOrderStatus,
} from "@/lib/partner";
import { PERMISSIONS } from "@/lib/permissions";
import type { OrderTracking } from "@/lib/partner";
import type { Courier, OrderStatus, StoreOrder } from "@/lib/types";
import type { MessageKey } from "@/lib/i18n";

type Filter = "active" | "all" | "completed";

const ACTIVE_STATUSES: OrderStatus[] = [
  "pending",
  "accepted",
  "preparing",
  "ready",
  "out_for_delivery",
];

const STATUS_MESSAGE: Record<OrderStatus, MessageKey> = {
  pending: "order.status.pending",
  accepted: "order.status.accepted",
  preparing: "order.status.preparing",
  ready: "order.status.ready",
  out_for_delivery: "order.status.out_for_delivery",
  delivered: "order.status.delivered",
  rejected: "order.status.rejected",
  cancelled: "order.status.cancelled",
};

const DELIVERY_STATUS_MESSAGE: Record<string, MessageKey> = {
  awaiting_courier: "orders.waitingCourier",
  assigned: "orders.courierAssigned",
  heading_to_restaurant: "delivery.headingToRestaurant",
  picked_up: "delivery.pickedUp",
  heading_to_customer: "delivery.headingToCustomer",
  delivered: "delivery.delivered",
  failed: "delivery.failed",
  cancelled: "delivery.cancelled",
};

/** Localised label for a delivery status, falling back to the raw value. */
function deliveryStatusLabel(
  status: string,
  t: (key: MessageKey) => string,
): string {
  const key = DELIVERY_STATUS_MESSAGE[status];
  return key ? t(key) : status;
}

const STATUS_BADGE: Record<
  OrderStatus,
  "neutral" | "success" | "warning" | "danger" | "info" | "support"
> = {
  pending: "warning",
  accepted: "info",
  preparing: "info",
  ready: "support",
  out_for_delivery: "support",
  delivered: "success",
  rejected: "danger",
  cancelled: "neutral",
};

const PAYMENT_BADGE: Record<
  string,
  "neutral" | "success" | "warning" | "danger" | "info"
> = {
  paid: "success",
  pending: "warning",
  failed: "danger",
  refunded: "info",
  cancelled: "neutral",
};

const PAYMENT_MESSAGE: Record<string, MessageKey> = {
  cash_on_delivery: "order.payment.cash_on_delivery",
  card: "order.payment.card",
};

const PAYMENT_STATUS_MESSAGE: Record<string, MessageKey> = {
  pending: "order.paymentStatus.pending",
  paid: "order.paymentStatus.paid",
  failed: "order.paymentStatus.failed",
  refunded: "order.paymentStatus.refunded",
  cancelled: "order.paymentStatus.cancelled",
};

const ACTOR_MESSAGE: Record<string, MessageKey> = {
  customer: "orders.actor.customer",
  store: "orders.actor.store",
  courier: "orders.actor.courier",
  admin: "orders.actor.admin",
  system: "orders.actor.system",
};

function shortId(id: string): string {
  return id.slice(0, 8).toUpperCase();
}

export default function OrdersPage() {
  const { t, locale } = useI18n();
  const { selectedStoreId } = useStore();
  const { can } = usePermissions();
  const [orders, setOrders] = useState<StoreOrder[]>([]);
  const [couriers, setCouriers] = useState<Courier[]>([]);
  const [tracking, setTracking] = useState<OrderTracking | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [updatedAt, setUpdatedAt] = useState<Date | null>(null);
  const [filter, setFilter] = useState<Filter>("active");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [rejecting, setRejecting] = useState<StoreOrder | null>(null);
  const [rejectReason, setRejectReason] = useState("");
  const [courierChoice, setCourierChoice] = useState<Record<string, string>>({});
  const [busyId, setBusyId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const load = useCallback(
    async (silent: boolean) => {
      if (!selectedStoreId) return;
      if (!silent) setLoading(true);
      try {
        const next = await listStoreOrders(selectedStoreId);
        setOrders(next);
        setUpdatedAt(new Date());
        setError(null);
      } catch (cause) {
        if (!silent) setError(cause);
      } finally {
        if (!silent) setLoading(false);
      }
    },
    [selectedStoreId],
  );

  useEffect(() => {
    if (!selectedStoreId) return;
    // Defer the first request by a tick: the effect must not synchronously
    // update state while React is still committing the render.
    const initial = window.setTimeout(() => void load(false), 0);
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") void load(true);
    }, 5000);
    return () => {
      window.clearTimeout(initial);
      window.clearInterval(timer);
    };
  }, [load, selectedStoreId]);

  useEffect(() => {
    if (!selectedStoreId || !can(PERMISSIONS.ordersManage)) return;
    let cancelled = false;
    listCouriers(selectedStoreId)
      .then((rows) => {
        if (!cancelled) setCouriers(rows);
      })
      .catch(() => {
        if (!cancelled) setCouriers([]);
      });
    return () => {
      cancelled = true;
    };
  }, [can, selectedStoreId]);

  const visibleOrders = useMemo(() => {
    if (filter === "active") {
      return orders.filter((order) => ACTIVE_STATUSES.includes(order.status));
    }
    if (filter === "completed") {
      return orders.filter(
        (order) =>
          order.status === "delivered" ||
          order.status === "cancelled" ||
          order.status === "rejected",
      );
    }
    return orders;
  }, [filter, orders]);

  const selected = orders.find((order) => order.id === selectedId) ?? null;

  const money = (amount: string, currency: string) =>
    new Intl.NumberFormat(locale === "ar" ? "ar-JO" : "en-JO", {
      style: "currency",
      currency,
      minimumFractionDigits: 3,
    }).format(Number(amount));

  const time = (value: string) =>
    new Intl.DateTimeFormat(locale === "ar" ? "ar-JO" : "en-JO", {
      hour: "2-digit",
      minute: "2-digit",
      day: "2-digit",
      month: "short",
    }).format(new Date(value));

  async function act(order: StoreOrder, action: () => Promise<unknown>) {
    setBusyId(order.id);
    setActionError(null);
    try {
      await action();
      await load(true);
    } catch {
      setActionError(t("orders.actionFailed"));
    } finally {
      setBusyId(null);
    }
  }

  function advance(order: StoreOrder, status: OrderStatus) {
    return act(order, () => updateOrderStatus(order.id, status));
  }

  async function confirmReject() {
    if (!rejecting) return;
    const order = rejecting;
    await act(order, async () => {
      await updateOrderStatus(order.id, "rejected", rejectReason.trim() || null);
      setRejecting(null);
      setRejectReason("");
    });
  }

  if (!selectedStoreId) return null;

  const manage = can(PERMISSIONS.ordersManage);

  return (
    <div className="stack" style={{ gap: "var(--s-5)" }}>
      <div className="page-head">
        <div className="page-title">
          <h1>{t("orders.title")}</h1>
          <p className="muted">{t("orders.subtitle")}</p>
        </div>
        <div className="cluster">
          <span className="muted" style={{ fontSize: "0.8rem" }}>
            {updatedAt
              ? `${t("orders.updatedAt")} ${updatedAt.toLocaleTimeString(
                  locale === "ar" ? "ar-JO" : "en-JO",
                  { hour: "2-digit", minute: "2-digit", second: "2-digit" },
                )}`
              : t("orders.autoRefresh")}
          </span>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => void load(false)}
            disabled={loading}
          >
            <IconRefresh size={16} />
            {t("orders.refresh")}
          </Button>
        </div>
      </div>

      {actionError ? <Alert variant="error">{actionError}</Alert> : null}

      <Tabs
        label={t("orders.title")}
        value={filter}
        onChange={(value) => setFilter(value as Filter)}
        items={[
          { id: "active", label: t("orders.filterActive") },
          { id: "completed", label: t("orders.filterCompleted") },
          { id: "all", label: t("orders.filterAll") },
        ]}
      />

      <AsyncBoundary
        loading={loading}
        error={error}
        onRetry={() => void load(false)}
        empty={visibleOrders.length === 0}
        emptyTitle={t("orders.emptyTitle")}
        emptyBody={t("orders.emptyBody")}
      >
        <div className="stack" style={{ gap: "var(--s-3)" }}>
          {visibleOrders.map((order) => (
            <OrderCard
              key={order.id}
              order={order}
              busy={busyId === order.id}
              manage={manage}
              couriers={couriers}
              courierChoice={courierChoice[order.id] ?? ""}
              onCourierChoice={(value) =>
                setCourierChoice((current) => ({
                  ...current,
                  [order.id]: value,
                }))
              }
              onOpen={() => setSelectedId(order.id)}
              onAdvance={advance}
              onReject={() => {
                setRejecting(order);
                setRejectReason("");
              }}
              onAssign={() =>
                act(order, () =>
                  assignCourier(order.id, courierChoice[order.id]),
                )
              }
              onRequestCourier={() =>
                act(order, () => requestCourier(order.id))
              }
              onTrack={() =>
                act(order, async () => {
                  const tracking = await getOrderTracking(order.id);
                  setSelectedId(order.id);
                  setTracking(tracking);
                })
              }
              onCancelDecision={(decision) =>
                act(order, () => decideCancellation(order.id, decision))
              }
              money={money}
              time={time}
            />
          ))}
        </div>
      </AsyncBoundary>

      <Modal
        open={Boolean(selected)}
        title={`${t("orders.details")} ${selected ? `#${shortId(selected.id)}` : ""}`}
        onClose={() => setSelectedId(null)}
        footer={
          <Button variant="secondary" onClick={() => setSelectedId(null)}>
            {t("common.close")}
          </Button>
        }
      >
        {selected ? (
          <OrderDetail
            order={selected}
            tracking={
              tracking && tracking.order_id === selected.id ? tracking : null
            }
            money={money}
            time={time}
          />
        ) : null}
      </Modal>

      <Modal
        open={Boolean(rejecting)}
        title={t("orders.rejectTitle")}
        onClose={() => setRejecting(null)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setRejecting(null)}>
              {t("common.cancel")}
            </Button>
            <Button
              variant="danger"
              onClick={() => void confirmReject()}
              disabled={busyId === rejecting?.id}
            >
              {t("orders.confirmReject")}
            </Button>
          </>
        }
      >
        <Field label={t("orders.rejectReason")} htmlFor="reject-reason">
          <Textarea
            id="reject-reason"
            rows={3}
            maxLength={500}
            value={rejectReason}
            placeholder={t("orders.reasonPlaceholder")}
            onChange={(event) => setRejectReason(event.target.value)}
          />
        </Field>
      </Modal>
    </div>
  );
}

function OrderCard({
  order,
  busy,
  manage,
  couriers,
  courierChoice,
  onCourierChoice,
  onOpen,
  onAdvance,
  onReject,
  onAssign,
  onRequestCourier,
  onTrack,
  onCancelDecision,
  money,
  time,
}: {
  order: StoreOrder;
  busy: boolean;
  manage: boolean;
  couriers: Courier[];
  courierChoice: string;
  onCourierChoice: (value: string) => void;
  onOpen: () => void;
  onAdvance: (order: StoreOrder, status: OrderStatus) => void;
  onReject: () => void;
  onAssign: () => void;
  onRequestCourier: () => void;
  onTrack: () => void;
  onCancelDecision: (decision: "approved" | "rejected") => void;
  money: (amount: string, currency: string) => string;
  time: (value: string) => string;
}) {
  const { t } = useI18n();
  const itemCount = order.items.reduce((total, line) => total + line.quantity, 0);
  const cancelPending = order.cancel_request_status === "pending";
  const assignable = order.status === "ready" || order.status === "accepted";

  return (
    <Card>
      <CardBody className="stack">
        <div className="cluster" style={{ justifyContent: "space-between" }}>
          <div className="stack stack-sm" style={{ gap: 2 }}>
            <span className="cluster">
              <strong className="num">#{shortId(order.id)}</strong>
              <Badge variant={STATUS_BADGE[order.status]}>
                {t(STATUS_MESSAGE[order.status])}
              </Badge>
              {order.is_test_order ? (
                <Badge variant="support">{t("orders.testOrder")}</Badge>
              ) : null}
            </span>
            <span className="muted" style={{ fontSize: "0.82rem" }}>
              {time(order.created_at)} · {t("orders.placedAt")}
            </span>
          </div>
          <strong className="num">{money(order.total, order.currency)}</strong>
        </div>

        <div className="cluster" style={{ gap: "var(--s-3)", flexWrap: "wrap" }}>
          <span>
            {itemCount} {t("orders.items")}
          </span>
          <Badge variant={PAYMENT_BADGE[order.payment_status] ?? "neutral"}>
            {paymentMethodLabel(order.payment_method, t)} ·{" "}
            {paymentStatusLabel(order.payment_status, t)}
          </Badge>
          {order.delivery_status ? (
            <span className="cluster" style={{ gap: 4 }}>
              <IconTruck size={16} />
              {deliveryStatusLabel(order.delivery_status, t)}
            </span>
          ) : null}
        </div>

        <p className="cluster muted" style={{ gap: 6, fontSize: "0.9rem" }}>
          <IconPin size={15} />
          <span>{order.delivery_address}</span>
          {order.customer_phone_e164 ? (
            <span className="num">· {order.customer_phone_e164}</span>
          ) : null}
        </p>

        {cancelPending ? (
          <Alert variant="warning">
            <strong>{t("orders.cancelRequest")}</strong>
            {order.cancel_request_reason ? (
              <p className="muted" style={{ marginBlockStart: 4 }}>
                {order.cancel_request_reason}
              </p>
            ) : null}
            {manage ? (
              <div className="cluster" style={{ marginBlockStart: 8 }}>
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={busy}
                  onClick={() => onCancelDecision("approved")}
                >
                  {t("orders.approveCancellation")}
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={busy}
                  onClick={() => onCancelDecision("rejected")}
                >
                  {t("orders.rejectCancellation")}
                </Button>
              </div>
            ) : null}
          </Alert>
        ) : null}

        {manage && !cancelPending ? (
          <div className="cluster" style={{ flexWrap: "wrap" }}>
            {order.status === "pending" ? (
              <>
                <Button
                  size="sm"
                  disabled={busy}
                  onClick={() => onAdvance(order, "accepted")}
                >
                  {t("orders.accept")}
                </Button>
                <Button
                  size="sm"
                  variant="danger"
                  disabled={busy}
                  onClick={onReject}
                >
                  {t("orders.reject")}
                </Button>
              </>
            ) : null}
            {order.status === "accepted" ? (
              <Button
                size="sm"
                disabled={busy}
                onClick={() => onAdvance(order, "preparing")}
              >
                {t("orders.prepare")}
              </Button>
            ) : null}
            {order.status === "preparing" ? (
              <Button
                size="sm"
                disabled={busy}
                onClick={() => onAdvance(order, "ready")}
              >
                {t("orders.ready")}
              </Button>
            ) : null}
            {assignable && !order.delivery_status && manage ? (
              <Button
                size="sm"
                variant="secondary"
                disabled={busy}
                onClick={onRequestCourier}
              >
                <IconTruck size={16} />
                {t("orders.requestCourier")}
              </Button>
            ) : null}
            {order.delivery_status === "awaiting_courier" ? (
              <span className="muted">{t("orders.offerPublished")}</span>
            ) : null}
            {order.delivery_status &&
            order.delivery_status !== "awaiting_courier" ? (
              <Button size="sm" variant="ghost" disabled={busy} onClick={onTrack}>
                {t("orders.trackCourier")}
              </Button>
            ) : null}
            {assignable && !order.delivery_status ? (
              couriers.length > 0 ? (
                <span className="cluster">
                  <Select
                    aria-label={t("orders.selectCourier")}
                    value={courierChoice}
                    onChange={(event) => onCourierChoice(event.target.value)}
                    style={{ minWidth: 180 }}
                  >
                    <option value="">{t("orders.selectCourier")}</option>
                    {couriers
                      .filter((courier) => courier.is_active)
                      .map((courier) => (
                        <option key={courier.id} value={courier.id}>
                          {courier.display_name}
                        </option>
                      ))}
                  </Select>
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={busy || !courierChoice}
                    onClick={onAssign}
                  >
                    <IconTruck size={16} />
                    {t("orders.assign")}
                  </Button>
                </span>
              ) : (
                <span className="muted">{t("orders.noCouriers")}</span>
              )
            ) : null}
            <Button size="sm" variant="ghost" onClick={onOpen}>
              {t("orders.details")}
            </Button>
          </div>
        ) : (
          <div className="cluster">
            <Button size="sm" variant="ghost" onClick={onOpen}>
              {t("orders.details")}
            </Button>
          </div>
        )}
      </CardBody>
    </Card>
  );
}

function paymentMethodLabel(
  method: string,
  t: (key: MessageKey) => string,
): string {
  const key = PAYMENT_MESSAGE[method];
  return key ? t(key) : method;
}

function paymentStatusLabel(
  status: string,
  t: (key: MessageKey) => string,
): string {
  const key = PAYMENT_STATUS_MESSAGE[status];
  return key ? t(key) : status;
}

function OrderDetail({
  order,
  tracking,
  money,
  time,
}: {
  order: StoreOrder;
  tracking: OrderTracking | null;
  money: (amount: string, currency: string) => string;
  time: (value: string) => string;
}) {
  const { t } = useI18n();
  return (
    <div className="stack" style={{ gap: "var(--s-4)" }}>
      <div className="cluster" style={{ justifyContent: "space-between" }}>
        <Badge variant={STATUS_BADGE[order.status]}>
          {t(STATUS_MESSAGE[order.status])}
        </Badge>
        <span className="muted">{time(order.created_at)}</span>
      </div>

      <dl className="stack stack-sm" style={{ gap: 6 }}>
        <div className="cluster" style={{ justifyContent: "space-between" }}>
          <dt className="muted">{t("orders.phone")}</dt>
          <dd className="num">{order.customer_phone_e164 ?? t("common.none")}</dd>
        </div>
        <div className="cluster" style={{ justifyContent: "space-between" }}>
          <dt className="muted">{t("orders.address")}</dt>
          <dd>{order.delivery_address}</dd>
        {tracking && tracking.order_id === order.id ? (
          <>
            <dt className="muted">{t("orders.courierPosition")}</dt>
            <dd className="num">
              {tracking.location
                ? `${Number(tracking.location.latitude).toFixed(5)}, ${Number(
                    tracking.location.longitude,
                  ).toFixed(5)}`
                : t("orders.courierNotAssigned")}
              {tracking.location && tracking.location_is_stale
                ? ` · ${t("orders.courierPositionStale")}`
                : null}
            </dd>
          </>
        ) : null}
        </div>
        <div className="cluster" style={{ justifyContent: "space-between" }}>
          <dt className="muted">{t("orders.paymentMethod")}</dt>
          <dd>
            {paymentMethodLabel(order.payment_method, t)} ·{" "}
            {paymentStatusLabel(order.payment_status, t)}
          </dd>
        </div>
        {order.customer_note ? (
          <div className="stack stack-sm" style={{ gap: 2 }}>
            <dt className="muted">{t("orders.note")}</dt>
            <dd>{order.customer_note}</dd>
          </div>
        ) : null}
      </dl>

      <section>
        <h4>{t("orders.items")}</h4>
        <ul className="list-rows" style={{ marginBlockStart: 8 }}>
          {order.items.map((line) => (
            <li key={line.id} className="list-row">
              <span>
                {line.quantity} × {line.item_name}
              </span>
              <span className="num">
                {money(line.line_total, line.currency)}
              </span>
            </li>
          ))}
        </ul>
        <dl className="stack stack-sm" style={{ gap: 4, marginBlockStart: 10 }}>
          <div className="cluster" style={{ justifyContent: "space-between" }}>
            <dt className="muted">{t("orders.subtotal")}</dt>
            <dd className="num">{money(order.subtotal, order.currency)}</dd>
          </div>
          <div className="cluster" style={{ justifyContent: "space-between" }}>
            <dt className="muted">{t("orders.deliveryFee")}</dt>
            <dd className="num">{money(order.delivery_fee, order.currency)}</dd>
          </div>
          <div
            className="cluster"
            style={{ justifyContent: "space-between", fontWeight: 700 }}
          >
            <dt>{t("orders.total")}</dt>
            <dd className="num">{money(order.total, order.currency)}</dd>
          </div>
        </dl>
      </section>

      <section>
        <h4>{t("orders.timeline")}</h4>
        <ol className="stack stack-sm" style={{ marginBlockStart: 8, gap: 8 }}>
          {[...order.events].reverse().map((event) => (
            <li key={event.id} className="cluster" style={{ gap: 8 }}>
              <Badge variant="neutral">
                {STATUS_MESSAGE[event.new_status as OrderStatus]
                  ? t(STATUS_MESSAGE[event.new_status as OrderStatus])
                  : event.new_status}
              </Badge>
              <span className="muted" style={{ fontSize: "0.82rem" }}>
                {ACTOR_MESSAGE[event.actor_type]
                  ? t(ACTOR_MESSAGE[event.actor_type])
                  : event.actor_type}{" "}
                · {time(event.created_at)}
              </span>
              {event.reason ? (
                <span style={{ fontSize: "0.86rem" }}>{event.reason}</span>
              ) : null}
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}
