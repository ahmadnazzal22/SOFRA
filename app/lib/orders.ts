"use client";

import { requestJson } from "./api";
import type { CustomerOrder, OrderQuote } from "./types";

export type OrderDraft = {
  branch_id: string;
  items: Array<{ item_id: string; quantity: number }>;
  delivery_address: string;
  latitude: number;
  longitude: number;
};

export const ACTIVE_STATUSES: CustomerOrder["status"][] = [
  "pending",
  "accepted",
  "preparing",
  "ready",
  "out_for_delivery",
];

export async function fetchQuote(draft: OrderDraft): Promise<OrderQuote> {
  return requestJson<OrderQuote>("/api/console/orders/quote", {
    method: "POST",
    body: JSON.stringify(draft),
  });
}

export type OrderQuoteConfirmation = {
  expectedTotal?: string;
  quoteFingerprint?: string | null;
  quoteExpiresAt?: string | null;
};

export async function createOrder(
  draft: OrderDraft,
  idempotencyKey: string,
  confirmation: string | OrderQuoteConfirmation,
): Promise<CustomerOrder> {
  const quoteConfirmation: OrderQuoteConfirmation =
    typeof confirmation === "string"
      ? { expectedTotal: confirmation }
      : confirmation;

  const headers: Record<string, string> = {
    "Idempotency-Key": idempotencyKey,
  };
  if (quoteConfirmation.expectedTotal) {
    headers["X-Expected-Order-Total"] = quoteConfirmation.expectedTotal;
  }
  if (quoteConfirmation.quoteFingerprint) {
    headers["X-Quote-Fingerprint"] = quoteConfirmation.quoteFingerprint;
  }
  if (quoteConfirmation.quoteExpiresAt) {
    headers["X-Quote-Expires-At"] = quoteConfirmation.quoteExpiresAt;
  }

  return requestJson<CustomerOrder>("/api/console/orders", {
    method: "POST",
    headers,
    body: JSON.stringify(draft),
  });
}

export async function fetchOrders(limit = 20): Promise<CustomerOrder[]> {
  return requestJson<CustomerOrder[]>(`/api/console/orders?limit=${limit}`);
}

export async function requestCancellation(
  orderId: string,
  reason: string,
): Promise<CustomerOrder> {
  return requestJson<CustomerOrder>(
    `/api/console/orders/${encodeURIComponent(orderId)}/cancel`,
    { method: "POST", body: JSON.stringify({ reason }) },
  );
}
