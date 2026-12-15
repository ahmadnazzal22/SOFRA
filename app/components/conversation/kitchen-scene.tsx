"use client";

import { Package, X } from "lucide-react";
import type { CustomerOrder, CustomerOrderStatus } from "@/app/lib/types";
import { priceFor } from "@/app/lib/format-locale";
import type { Locale } from "@/app/lib/locale";

/**
 * The post-confirmation tracker. It only ever renders for an order the backend
 * returned; every status shown here is read from that order, and nothing
 * advances a step on its own.
 */
export type SceneOrder = {
  id: string;
  status: CustomerOrderStatus;
  total: string;
  currency: string;
  created_at: string;
  items: Array<{ item_name: string; quantity: number }>;
};

export type ScenePhase =
  | "waiting"
  | "cooking"
  | "plated"
  | "delivering"
  | "delivered"
  | "stopped";

const PHASE_BY_STATUS: Record<CustomerOrderStatus, ScenePhase> = {
  pending: "waiting",
  accepted: "waiting",
  preparing: "cooking",
  ready: "plated",
  out_for_delivery: "delivering",
  delivered: "delivered",
  delivery_failed: "stopped",
  rejected: "stopped",
  cancelled: "stopped",
};

const STEP_INDEX: Record<CustomerOrderStatus, number> = {
  pending: 0,
  accepted: 0,
  preparing: 1,
  ready: 2,
  out_for_delivery: 3,
  delivered: 4,
  delivery_failed: -1,
  rejected: -1,
  cancelled: -1,
};

const STATUS_AR: Record<string, string> = {
  pending: "بانتظار قبول المطعم",
  accepted: "قبلها المطعم",
  preparing: "قيد التحضير",
  ready: "جاهز",
  out_for_delivery: "خرج للتوصيل",
  delivered: "تم التسليم",
  rejected: "مرفوض",
  cancelled: "ملغى",
};

const STATUS_EN: Record<string, string> = {
  pending: "Waiting for the restaurant",
  accepted: "Accepted",
  preparing: "Preparing",
  ready: "Ready",
  out_for_delivery: "Out for delivery",
  delivered: "Delivered",
  rejected: "Rejected",
  cancelled: "Cancelled",
};

const TITLE_AR: Record<ScenePhase, string> = {
  waiting: "طلبك وصل المطعم",
  cooking: "طلبك قيد التحضير",
  plated: "طلبك جاهز عند المطعم",
  delivering: "طلبك في الطريق إليك",
  delivered: "وصل طلبك — بالهنا والشفا",
  stopped: "توقّف هذا الطلب",
};

const TITLE_EN: Record<ScenePhase, string> = {
  waiting: "Your order is at the restaurant",
  cooking: "Your order is being prepared",
  plated: "Your order is ready",
  delivering: "Your order is on the way",
  delivered: "Delivered — enjoy your meal",
  stopped: "This order stopped",
};

export function KitchenScene({
  order,
  locale,
  onDismiss,
}: {
  order: SceneOrder;
  locale: Locale;
  onDismiss: () => void;
}) {
  const ar = locale !== "en";
  const phase = PHASE_BY_STATUS[order.status] ?? "waiting";
  const reached = STEP_INDEX[order.status] ?? -1;
  const status = (ar ? STATUS_AR : STATUS_EN)[order.status] ?? order.status;
  const steps = ar
    ? ["تم التأكيد", "التحضير", "جاهز", "في الطريق", "تم التسليم"]
    : ["Confirmed", "Preparing", "Ready", "On the way", "Delivered"];

  return (
    <section
      className={`cnv-track cnv-track--${phase}`}
      aria-label={ar ? "تتبّع الطلب" : "Order tracking"}
    >
      <header className="cnv-track-head">
        <div className="cnv-track-heading">
          <p className="cnv-track-kicker">
            <Package size={12} aria-hidden="true" />
            {ar ? "تتبّع مباشر" : "Live tracking"}
          </p>
          <h2 className="cnv-track-title">
            {ar ? TITLE_AR[phase] : TITLE_EN[phase]}
          </h2>
        </div>
        <div className="cnv-track-headside">
          <span className={`cnv-track-badge cnv-track-badge--${phase}`}>{status}</span>
          <button
            type="button"
            className="cnv-track-close"
            onClick={onDismiss}
            aria-label={ar ? "إخفاء التتبّع" : "Hide tracking"}
          >
            <X size={13} aria-hidden="true" />
          </button>
        </div>
      </header>

      <div className="cnv-track-bill">
        <p className="cnv-track-total">
          {order.total ? <bdi>{priceFor(order.total, order.currency, locale)}</bdi> : "—"}
        </p>
        <p className="cnv-track-id" dir="ltr">
          #{order.id.slice(0, 8)}
        </p>
      </div>

      <ol className="cnv-track-steps">
        {steps.map((step, index) => {
          const done = reached > index;
          const current = reached === index;
          return (
            <li
              key={step}
              className={done ? "is-done" : current ? "is-current" : ""}
              aria-current={current ? "step" : undefined}
            >
              <span className="cnv-track-dot" aria-hidden="true" />
              <span>{step}</span>
            </li>
          );
        })}
      </ol>

      <p className="cnv-track-note">
        {ar
          ? `الحالة الحقيقية لطلبك #${order.id.slice(0, 8)} من النظام — لا نعرض اكتمالاً أو توصيلاً قبل أن يؤكّده المطعم.`
          : `Live status of order #${order.id.slice(0, 8)} from the system — nothing is marked complete or delivered until the restaurant confirms it.`}
      </p>
    </section>
  );
}

/**
 * The stage follows the most advanced in-flight order in a card, not simply
 * the newest: a just-placed pending order must not shadow an order that is
 * already ready. Delivered orders are staged only when nothing is in flight;
 * with only stopped orders left, the first card entry keeps prior behaviour.
 */
export function pickSceneOrder(orders: CustomerOrder[]): CustomerOrder | undefined {
  const inFlight = orders.filter(
    (order) => STEP_INDEX[order.status] >= 0 && order.status !== "delivered",
  );
  const pool =
    inFlight.length > 0
      ? inFlight
      : orders.filter((order) => order.status === "delivered");
  if (pool.length === 0) return orders[0];
  return [...pool].sort(
    (a, b) =>
      STEP_INDEX[b.status] - STEP_INDEX[a.status] ||
      b.created_at.localeCompare(a.created_at),
  )[0];
}

export function sceneOrderFrom(order: CustomerOrder): SceneOrder {
  return {
    id: order.id,
    status: order.status,
    total: order.total,
    currency: order.currency,
    created_at: order.created_at,
    items: order.items.map((item) => ({
      item_name: item.item_name,
      quantity: item.quantity,
    })),
  };
}
