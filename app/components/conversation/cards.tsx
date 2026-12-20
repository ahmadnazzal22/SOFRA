"use client";

import {
  CircleAlert,
  Clock,
  MapPin,
  Minus,
  Plus,
  ShoppingBag,
  Trash2,
  UtensilsCrossed,
} from "lucide-react";
import { useState } from "react";
import { addToCart, useCart } from "@/app/lib/cart";
import { cleanDescription, dishInitial, splitBranchName } from "@/app/lib/clean";
import { clockFor, dateFor, distanceFor, priceFor, weekdayFor } from "@/app/lib/format-locale";
import { useLocale } from "@/app/lib/locale";
import type {
  Branch,
  CustomerOrder,
  OpeningHour,
  OrderQuote,
  PublicMenu,
  SearchResult,
} from "@/app/lib/types";
import { Badge } from "@/app/components/ui/badge";
import { Button } from "@/app/components/ui/button";
import "./conversation.css";
import { cssNamespace } from "@/app/lib/css";

const s = cssNamespace("cnv-");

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

const STATUS_AR: Record<string, string> = {
  pending: "بانتظار قبول المطعم",
  accepted: "قبلها المطعم",
  preparing: "قيد التحضير",
  ready: "جاهز",
  out_for_delivery: "في الطريق إليك",
  delivered: "تم التسليم",
  rejected: "مرفوض",
  cancelled: "ملغى",
};

const EVENT_EN: Record<string, string> = {
  status_transition: "Status changed",
  cancellation_requested: "Cancellation requested",
  cancellation_decision: "Cancellation decision",
  courier_assigned: "Courier assigned",
  courier_accepted: "Courier accepted",
};

const EVENT_AR: Record<string, string> = {
  status_transition: "تغيّر الحالة",
  cancellation_requested: "طلب إلغاء",
  cancellation_decision: "قرار الإلغاء",
  courier_assigned: "تعيين المندوب",
  courier_accepted: "قبول المندوب",
};

const ACTOR_EN: Record<string, string> = {
  customer: "Customer",
  store: "Restaurant",
  admin: "Admin",
};

const ACTOR_AR: Record<string, string> = {
  customer: "العميل",
  store: "المطعم",
  admin: "الإدارة",
};

/** A pending order is cancelled directly; later states only request it. */
const REQUEST_CANCEL_STATUSES = new Set([
  "accepted",
  "preparing",
  "ready",
  "out_for_delivery",
]);

function dishToLine(result: SearchResult) {
  const { brand, branch } = splitBranchName(result.branch_name);
  return {
    branchId: result.branch_id,
    branchName: `${brand} — ${branch}`,
    branchAddress: result.address,
    itemId: result.item_id,
    itemName: result.item_name,
    price: result.price,
    currency: result.currency,
    isTestData: result.is_test_data,
  };
}

export function DishResults({ results }: { results: SearchResult[] }) {
  return (
    <ul className={s.dishList}>
      {results.map((result) => (
        <DishRow key={`${result.branch_id}-${result.item_id}`} result={result} />
      ))}
    </ul>
  );
}

function DishRow({ result }: { result: SearchResult }) {
  const { locale, t } = useLocale();
  const [state, setState] = useState<"idle" | "added" | "blocked">("idle");
  const { branch, brand } = splitBranchName(result.branch_name);
  const description = cleanDescription(result.description, result.item_name);
  const distance = distanceFor(result.distance_m, locale);

  return (
    <li className={s.dishRow}>
      <span
        className={`${s.dishTile} ${s[`tone${(dishInitial(result.item_name).charCodeAt(0) % 4) + 1}`]}`}
        aria-hidden="true"
      >
        {dishInitial(result.item_name)}
      </span>
      <div className={s.dishBody}>
        <div className={s.dishTop}>
          <h4 className={s.dishName}>{result.item_name}</h4>
          <span className={s.dishPrice}>
            <bdi>{priceFor(result.price, result.currency, locale)}</bdi>
          </span>
        </div>
        <p className={s.dishMeta}>
          {result.brand_name} · {branch}
          {distance ? ` · ${distance}` : ""}
        </p>
        {description ? <p className={s.dishDesc}>{description}</p> : null}
        <div className={s.dishFoot}>
          <Button
            size="sm"
            variant={state === "added" ? "ghost" : "secondary"}
            onClick={() => {
              const outcome = addToCart(dishToLine(result));
              setState(outcome.ok ? "added" : "blocked");
              if (outcome.ok) window.setTimeout(() => setState("idle"), 2600);
            }}
          >
            {state === "added" ? t("dish.added") : t("dish.add")}
            {state === "idle" ? <Plus size={14} /> : null}
          </Button>
          {state === "blocked" ? <span className={s.inlineWarn}>{t("dish.blocked")}</span> : null}
        </div>
        <span className="sr-only">
          {brand} {branch}
        </span>
      </div>
    </li>
  );
}

export function BranchResults({
  branches,
  onOpenMenu,
}: {
  branches: Branch[];
  onOpenMenu: (branch: Branch) => void;
}) {
  const { locale, t } = useLocale();
  return (
    <ul className={s.branchList}>
      {branches.map((branch) => {
        const { brand, branch: branchLabel } = splitBranchName(branch.name);
        const open = branch.test_service_status === "open";
        return (
          <li key={branch.id} className={s.branchRow}>
            <div className={s.branchHead}>
              <div>
                <h4 className={s.branchName}>{brand}</h4>
                <p className={s.branchMeta}>
                  {branchLabel} · {branch.city ?? "—"}
                </p>
              </div>
              <Badge tone={open ? "open" : "closed"}>
                {open
                  ? t("branch.open")
                  : branch.test_service_status === "closed"
                    ? t("branch.closed")
                    : t("branch.unknown")}
              </Badge>
            </div>
            <p className={s.branchAddress}>
              <MapPin size={14} aria-hidden="true" />
              {branch.address ?? t("branch.addressUnknown")}
            </p>
            <div className={s.branchFoot}>
              <span className={s.branchFee}>
                {branch.delivery_fee ? (
                  <bdi>
                    {t("branch.delivery", { price: priceFor(branch.delivery_fee, "JOD", locale) })}
                  </bdi>
                ) : null}
              </span>
              <Button size="sm" variant="secondary" onClick={() => onOpenMenu(branch)}>
                {t("branch.showMenu")}
              </Button>
            </div>
          </li>
        );
      })}
    </ul>
  );
}

export function MenuCard({
  branch,
  menus,
  hours,
  onAdd,
}: {
  branch: Branch;
  menus: PublicMenu[];
  hours: OpeningHour[];
  onAdd: (args: {
    branchId: string;
    branchName: string;
    branchAddress: string | null;
    itemId: string;
    itemName: string;
    price: string;
    currency: string;
    isTestData: boolean;
  }) => "ok" | "blocked";
}) {
  const { locale, t } = useLocale();
  const [menuId, setMenuId] = useState(menus[0]?.id ?? "");
  const menu = menus.find((row) => row.id === menuId) ?? menus[0];
  const [active, setActive] = useState(menu?.categories[0]?.id ?? "");
  const [flash, setFlash] = useState("");
  const categories = (menu?.categories ?? []).filter((category) => category.items.length > 0);
  const activeCategory = categories.find((category) => category.id === active) ?? categories[0];
  const { brand, branch: branchLabel } = splitBranchName(branch.name);
  const today = new Date().getDay();
  const todayHours = hours.find((row) => row.day_of_week === today && row.is_active);

  return (
    <div className={s.menuCard}>
      <header className={s.menuHead}>
        <div>
          <h4 className={s.menuTitle}>{brand}</h4>
          <p className={s.branchMeta}>
            {branchLabel} · {branch.city ?? "—"}
          </p>
        </div>
        {branch.is_test_data ? <Badge tone="accent">{t("menu.test")}</Badge> : null}
      </header>

      {todayHours ? (
        <p className={s.menuHours}>
          <Clock size={14} aria-hidden="true" />
          {weekdayFor(today, locale)} {clockFor(todayHours.opens_at, locale)} —{" "}
          {clockFor(todayHours.closes_at, locale)}
        </p>
      ) : null}

      {menus.length > 1 ? (
        <div className={s.menuSwitch} role="tablist" aria-label={t("menu.switch")}>
          {menus.map((row) => (
            <button
              key={row.id}
              type="button"
              role="tab"
              aria-selected={row.id === menu?.id}
              className={`${s.menuSwitchTab} ${row.id === menu?.id ? s.menuSwitchActive : ""}`}
              onClick={() => {
                setMenuId(row.id);
                setActive(row.categories[0]?.id ?? "");
              }}
            >
              {row.name}
            </button>
          ))}
        </div>
      ) : null}

      {categories.length > 1 ? (
        <div className={s.menuTabs} role="tablist" aria-label={t("menu.tabs")}>
          {categories.map((category) => (
            <button
              key={category.id}
              type="button"
              role="tab"
              aria-selected={category.id === activeCategory?.id}
              className={`${s.menuTab} ${category.id === activeCategory?.id ? s.menuTabActive : ""}`}
              onClick={() => setActive(category.id)}
            >
              {category.name}
            </button>
          ))}
        </div>
      ) : null}

      <ul className={s.menuItems}>
        {(activeCategory?.items ?? []).map((item) => (
          <li key={item.id} className={s.menuItem}>
            <div className={s.menuItemBody}>
              <p className={s.menuItemName}>{item.name}</p>
              {cleanDescription(item.description, item.name) ? (
                <p className={s.dishDesc}>{cleanDescription(item.description, item.name)}</p>
              ) : null}
            </div>
            <div className={s.menuItemSide}>
              <span className={s.dishPrice}>
                <bdi>{priceFor(item.price, item.currency, locale)}</bdi>
              </span>
              <Button
                size="sm"
                variant="ghost"
                disabled={!item.is_available}
                onClick={() => {
                  const outcome = onAdd({
                    branchId: branch.id,
                    branchName: `${brand} — ${branchLabel}`,
                    branchAddress: branch.address,
                    itemId: item.id,
                    itemName: item.name,
                    price: item.price,
                    currency: item.currency,
                    isTestData: item.is_test_data,
                  });
                  setFlash(
                    outcome === "ok"
                      ? t("menu.added", { name: item.name })
                      : t("menu.blocked"),
                  );
                  window.setTimeout(() => setFlash(""), 2400);
                }}
              >
                {item.is_available ? t("dish.add") : t("menu.unavailable")}
              </Button>
            </div>
          </li>
        ))}
      </ul>

      <div className={s.menuFoot}>
        {flash ? <span className={s.inlineOk}>{flash}</span> : <span />}
        <span className={s.menuNote}>{t("menu.note")}</span>
      </div>
    </div>
  );
}

export function CartCard({ onCheckout }: { onCheckout: () => void }) {
  const { locale, t } = useLocale();
  const cart = useCart();

  if (!cart.hydrated || cart.lines.length === 0) {
    return <p className={s.mutedNote}>{t("cart.empty")}</p>;
  }

  return (
    <div className={s.cartCard}>
      <header className={s.cartHead}>
        <span className={s.cartTitle}>
          <ShoppingBag size={16} aria-hidden="true" /> {cart.branchName}
        </span>
        <button type="button" className={s.cartClear} onClick={cart.clear}>
          {t("cart.clear")}
        </button>
      </header>

      <ul className={s.cartLines}>
        {cart.lines.map((line) => (
          <li key={line.itemId} className={s.cartLine}>
            <div className={s.cartLineBody}>
              <p className={s.cartLineName}>{line.itemName}</p>
              <p className={s.cartLineMeta}>
                {t("cart.unit", { price: priceFor(line.price, line.currency, locale) })}
              </p>
            </div>
            <div className={s.stepper}>
              <button
                type="button"
                aria-label={t("cart.inc", { name: line.itemName })}
                onClick={() => cart.increment(line.itemId)}
              >
                <Plus size={14} />
              </button>
              <span aria-live="polite">{line.quantity}</span>
              <button
                type="button"
                aria-label={t("cart.dec", { name: line.itemName })}
                onClick={() => cart.decrement(line.itemId)}
              >
                <Minus size={14} />
              </button>
            </div>
            <button
              type="button"
              className={s.cartRemove}
              aria-label={t("cart.remove", { name: line.itemName })}
              onClick={() => cart.remove(line.itemId)}
            >
              <Trash2 size={15} />
            </button>
          </li>
        ))}
      </ul>

      <div className={s.cartTotal}>
        <span>{t("cart.total", { n: cart.count })}</span>
        <strong>
          <bdi>{priceFor(cart.subtotal, cart.currency ?? "JOD", locale)}</bdi>
        </strong>
      </div>

      <Button onClick={onCheckout} block>
        {t("cart.checkout")}
      </Button>
      <p className={s.cartFine}>{t("cart.fine")}</p>
    </div>
  );
}

export function QuoteCard({
  quote,
  busy,
  onConfirm,
}: {
  quote: OrderQuote;
  busy: boolean;
  onConfirm: () => void;
}) {
  const { locale, t } = useLocale();
  const breakdown = quote.delivery_breakdown ?? null;
  const promotions = quote.applied_promotions ?? [];
  const promotionDiscount = Number(quote.promotion_discount ?? "0");
  const deliveryDiscount = Number(quote.delivery_discount ?? "0");
  const loyaltyDiscount = Number(quote.loyalty_discount ?? "0");
  const discountTotal = Number(quote.discount_total ?? "0");
  const deliveryGross = deliveryDiscount
    ? (Number(quote.delivery_fee) + deliveryDiscount).toFixed(3)
    : quote.delivery_fee;
  return (
    <div className={s.quoteCard}>
      <ul className={s.quoteLines}>
        {quote.items.map((item) => (
          <li key={item.item_id}>
            <span>
              {item.quantity}× {item.item_name}
            </span>
            <span>
              {Number(item.discount_amount ?? "0") > 0 ? (
                <s>{priceFor(item.line_total, item.currency, locale)}</s>
              ) : null}{" "}
              <bdi>
                {priceFor(
                  (
                    Number(item.line_total) - Number(item.discount_amount ?? "0")
                  ).toFixed(3),
                  item.currency,
                  locale,
                )}
              </bdi>
            </span>
          </li>
        ))}
      </ul>
      {breakdown ? (
        <p className={s.quoteMeta}>
          {t("quote.distance", { km: breakdown.distance_km })}
          {breakdown.zone_name
            ? ` · ${t("quote.zone", { zone: breakdown.zone_name })}`
            : ""}
        </p>
      ) : null}
      <dl className={s.quoteTotals}>
        <div>
          <dt>{t("quote.subtotal")}</dt>
          <dd>{priceFor(quote.subtotal, quote.currency, locale)}</dd>
        </div>
        {promotionDiscount > 0 ? (
          <div className={s.quoteDiscount}>
            <dt>{t("quote.promotionDiscount")}</dt>
            <dd>-{priceFor(quote.promotion_discount ?? "0", quote.currency, locale)}</dd>
          </div>
        ) : null}
        <div>
          <dt>{t("quote.delivery")}</dt>
          <dd>
            {deliveryDiscount > 0 ? (
              <>
                <s>{priceFor(deliveryGross, quote.currency, locale)}</s>{" "}
              </>
            ) : null}
            {priceFor(quote.delivery_fee, quote.currency, locale)}
          </dd>
        </div>
        {deliveryDiscount > 0 ? (
          <div className={s.quoteDiscount}>
            <dt>{t("quote.deliveryDiscount")}</dt>
            <dd>
              -{priceFor(quote.delivery_discount ?? "0", quote.currency, locale)}
            </dd>
          </div>
        ) : null}
        {loyaltyDiscount > 0 ? (
          <div className={s.quoteDiscount}>
            <dt>
              {t("quote.loyaltyDiscount")}
              {quote.loyalty_points_redeemed
                ? ` (${quote.loyalty_points_redeemed})`
                : ""}
            </dt>
            <dd>-{priceFor(quote.loyalty_discount ?? "0", quote.currency, locale)}</dd>
          </div>
        ) : null}
        {discountTotal > 0 ? (
          <div className={s.quoteDiscount}>
            <dt>{t("quote.discountTotal")}</dt>
            <dd>-{priceFor(quote.discount_total ?? "0", quote.currency, locale)}</dd>
          </div>
        ) : null}
        <div className={s.quoteGrand}>
          <dt>{t("quote.total")}</dt>
          <dd>{priceFor(quote.total, quote.currency, locale)}</dd>
        </div>
      </dl>
      {promotions.length > 0 ? (
        <p className={s.quoteNote}>
          {t("quote.promotions")}:{" "}
          {promotions.map((promo) => promo.name).join(" · ")}
        </p>
      ) : null}
      {breakdown?.free_delivery_applied ? (
        <p className={s.quoteNote}>{t("quote.freeDelivery")}</p>
      ) : null}
      {Number(breakdown?.fuel_adjustment ?? "0") > 0 ? (
        <p className={s.quoteNote}>
          {t("quote.fuel", {
            amount: priceFor(
              breakdown?.fuel_adjustment ?? "0",
              quote.currency,
              locale,
            ),
          })}
        </p>
      ) : null}
      {quote.loyalty_points_balance != null && quote.loyalty_points_balance > 0 ? (
        <p className={s.quoteNote}>
          {t("quote.pointsBalance", {
            points: quote.loyalty_points_balance,
            max: quote.max_redeemable_points ?? 0,
          })}
        </p>
      ) : null}
      {quote.is_test_order ? (
        <p className={s.testNote}>
          <CircleAlert size={14} aria-hidden="true" /> {t("quote.test")}
        </p>
      ) : null}
      <Button onClick={onConfirm} disabled={busy} block>
        {busy ? t("quote.confirming") : t("quote.confirm")}
      </Button>
    </div>
  );
}

export function OrderCards({
  orders,
  onCancel,
}: {
  orders: CustomerOrder[];
  onCancel: (orderId: string, reason: string) => Promise<void>;
}) {
  return (
    <ul className={s.orderList}>
      {orders.map((order) => (
        <OrderCard key={order.id} order={order} onCancel={onCancel} />
      ))}
    </ul>
  );
}

function OrderCard({
  order,
  onCancel,
}: {
  order: CustomerOrder;
  onCancel: (orderId: string, reason: string) => Promise<void>;
}) {
  const { locale, t } = useLocale();
  const [reason, setReason] = useState("");
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const waitForDecision = order.cancel_request_status === "pending";
  const directCancel = order.status === "pending" && !waitForDecision;
  const requestCancel = REQUEST_CANCEL_STATUSES.has(order.status) && !waitForDecision;
  const status = (locale === "en" ? STATUS_EN : STATUS_AR)[order.status] ?? order.status;
  const statusFor = (value: string) =>
    (locale === "en" ? STATUS_EN : STATUS_AR)[value] ?? value;
  const eventFor = (value: string) =>
    (locale === "en" ? EVENT_EN : EVENT_AR)[value] ?? value;
  const actorFor = (value: string) =>
    (locale === "en" ? ACTOR_EN : ACTOR_AR)[value] ?? value;

  async function sendCancel(value: string) {
    setBusy(true);
    try {
      await onCancel(order.id, value.trim());
    } finally {
      setBusy(false);
      setOpen(false);
    }
  }

  return (
    <li className={s.orderCard}>
      <header className={s.orderHead}>
        <span className={s.orderStatus}>{status}</span>
        <span className={s.orderTotal}>
          <bdi>{priceFor(order.total, order.currency, locale)}</bdi>
        </span>
      </header>
      <p className={s.orderMeta}>
        {order.items.length} · {dateFor(order.created_at, locale)}
        {order.cancel_request_status
          ? ` · ${t("order.cancelRequested", { status: order.cancel_request_status })}`
          : ""}
      </p>
      <ul className={s.orderItems}>
        {order.items.map((item) => (
          <li key={item.item_id}>
            {item.quantity}× {item.item_name}
          </li>
        ))}
      </ul>

      {order.events.length > 0 ? (
        <section className={s.timeline} aria-label={t("order.timeline")}>
          <h4 className={s.timelineTitle}>{t("order.timeline")}</h4>
          <ol className={s.timelineList}>
            {order.events.map((event) => (
              <li key={event.id} className={s.timelineEvent}>
                <span className={s.timelineEventType}>{eventFor(event.event_type)}</span>
                <span className={s.timelineStatus}>
                  {event.previous_status && event.previous_status !== event.new_status
                    ? `${statusFor(event.previous_status)} → `
                    : ""}
                  {statusFor(event.new_status)}
                </span>
                <span className={s.timelineMeta}>
                  {t("order.eventActor", {
                    actor: actorFor(event.actor_type),
                    id: event.actor_user_id.slice(0, 8),
                  })}
                  {" · "}
                  {dateFor(event.created_at, locale)}
                </span>
                {event.reason ? (
                  <span className={s.timelineReason}>{event.reason}</span>
                ) : null}
              </li>
            ))}
          </ol>
        </section>
      ) : null}

      {waitForDecision ? (
        <p className={s.mutedNote}>{t("order.awaitingDecision")}</p>
      ) : directCancel ? (
        <Button
          size="sm"
          variant="ghost"
          disabled={busy}
          onClick={() => void sendCancel(t("order.cancelReasonDefault"))}
        >
          {busy ? t("order.sending") : t("order.cancelNow")}
        </Button>
      ) : requestCancel ? (
        open ? (
          <div className={s.cancelBox}>
            <label className={s.cancelLabel} htmlFor={`reason-${order.id}`}>
              {t("order.reason")}
            </label>
            <input
              id={`reason-${order.id}`}
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              placeholder={t("order.reasonPlaceholder")}
              className={s.cancelInput}
            />
            <div className={s.cancelActions}>
              <Button
                size="sm"
                variant="secondary"
                disabled={busy || reason.trim().length < 3}
                onClick={() => void sendCancel(reason)}
              >
                {busy ? t("order.sending") : t("order.sendCancel")}
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setOpen(false)}>
                {t("order.undo")}
              </Button>
            </div>
          </div>
        ) : (
          <Button size="sm" variant="ghost" onClick={() => setOpen(true)}>
            {t("order.cancel")}
          </Button>
        )
      ) : null}
    </li>
  );
}

export function StarterChips({
  chips,
  onSend,
}: {
  chips: Array<{ label: string; message?: string }>;
  onSend: (message: string) => void;
}) {
  return (
    <div className={s.chipRow}>
      {chips.map((chip) =>
        chip.message ? (
          <button
            key={chip.label}
            type="button"
            className={s.chip}
            onClick={() => onSend(chip.message as string)}
          >
            <UtensilsCrossed size={13} aria-hidden="true" />
            {chip.label}
          </button>
        ) : null,
      )}
    </div>
  );
}
