"use client";

/**
 * Customer profile and account summary reads/writes.
 *
 * Everything here goes through the first-party BFF (`/api/console/...`), which
 * relays to the approved backend with the HttpOnly session cookies. No number is
 * ever estimated in the UI: the summary is computed from the order records the
 * backend returns, and the points balance is read from `/loyalty/account`.
 */

import { requestJson } from "./api";
import type {
  CustomerOrder,
  CustomerUser,
  LoyaltyAccount,
  OrderSummary,
} from "./types";

/** The only profile field the backend can persist today (`PATCH /auth/me/profile`). */
export async function updateMyProfile(fullName: string): Promise<CustomerUser> {
  return requestJson<CustomerUser>("/api/console/auth/me/profile", {
    method: "PATCH",
    body: JSON.stringify({ full_name: fullName }),
  });
}

export async function fetchLoyaltyAccount(): Promise<LoyaltyAccount> {
  return requestJson<LoyaltyAccount>("/api/console/loyalty/account");
}

const ORDER_PAGE_SIZE = 100;
/** The backend caps `limit` at 100, so paging is the only complete read. */
const MAX_ORDER_PAGES = 50;

/** Every order of the signed-in customer, read page by page. */
export async function fetchAllOrders(): Promise<CustomerOrder[]> {
  const orders: CustomerOrder[] = [];
  for (let page = 0; page < MAX_ORDER_PAGES; page += 1) {
    const batch = await requestJson<CustomerOrder[]>(
      `/api/console/orders?limit=${ORDER_PAGE_SIZE}&offset=${page * ORDER_PAGE_SIZE}`,
    );
    orders.push(...batch);
    if (batch.length < ORDER_PAGE_SIZE) break;
  }
  return orders;
}

/**
 * Business rule, taken from the backend's order lifecycle:
 * - successful: `delivered` (the only final state that ends with the customer
 *   receiving the order);
 * - failed: `delivery_failed` and `rejected` (both final, both without a
 *   delivery);
 * - `cancelled` is reported on its own, and in-flight orders are "active":
 *   neither counts as a success or a failure.
 */
const SUCCESSFUL_STATUSES = new Set(["delivered"]);
const FAILED_STATUSES = new Set(["delivery_failed", "rejected"]);
const CANCELLED_STATUSES = new Set(["cancelled"]);

export function summarizeOrders(orders: CustomerOrder[]): OrderSummary {
  const byStatus: Record<string, number> = {};
  for (const order of orders) {
    const status = String(order.status);
    byStatus[status] = (byStatus[status] ?? 0) + 1;
  }
  let successful = 0;
  let failed = 0;
  let cancelled = 0;
  for (const [status, count] of Object.entries(byStatus)) {
    if (SUCCESSFUL_STATUSES.has(status)) successful += count;
    else if (FAILED_STATUSES.has(status)) failed += count;
    else if (CANCELLED_STATUSES.has(status)) cancelled += count;
  }
  return {
    total: orders.length,
    successful,
    failed,
    active: orders.length - successful - failed - cancelled,
    cancelled,
    byStatus,
  };
}
