import { ApiError, requestJson } from "./api";

export class CourierApiError extends Error {
  readonly status: number;
  readonly issues: { field: string; message: string }[];

  constructor(message: string, status: number, issues: { field: string; message: string }[] = []) {
    super(message);
    this.name = "CourierApiError";
    this.status = status;
    this.issues = issues;
  }

  get isNetworkError(): boolean {
    return this.status === 0;
  }
}

function toCourierError(error: unknown): unknown {
  if (error instanceof ApiError) {
    return new CourierApiError(error.message, error.status, error.issues);
  }
  return error;
}

async function courierRequest<T>(path: string, init?: RequestInit): Promise<T> {
  try {
    return await requestJson<T>(path, init);
  } catch (error) {
    throw toCourierError(error);
  }
}

const CONSOLE_PREFIX = "/api/console";

export async function courierLogin(username: string, password: string): Promise<void> {
  await courierRequest("/api/session/courier-login", {
    method: "POST",
    body: JSON.stringify({ username, password }),
  });
}

export async function courierLogout(): Promise<void> {
  await courierRequest("/api/session/logout", { method: "POST" });
}

export async function courierOffers(limit: number): Promise<import("./types").CourierOffer[]> {
  return courierRequest(`${CONSOLE_PREFIX}/courier/offers?limit=${limit}`);
}

export async function courierDeliveries(limit: number): Promise<import("./types").CourierDelivery[]> {
  return courierRequest(`${CONSOLE_PREFIX}/courier/deliveries?limit=${limit}`);
}

export async function courierDelivery(orderId: string): Promise<import("./types").CourierDelivery> {
  return courierRequest(`${CONSOLE_PREFIX}/orders/${encodeURIComponent(orderId)}/delivery`);
}

export async function acceptOffer(offerId: string): Promise<void> {
  await courierRequest(`${CONSOLE_PREFIX}/courier/offers/${encodeURIComponent(offerId)}/accept`, {
    method: "POST",
  });
}

export async function rejectOffer(offerId: string): Promise<void> {
  await courierRequest(`${CONSOLE_PREFIX}/courier/offers/${encodeURIComponent(offerId)}/reject`, {
    method: "POST",
  });
}

export async function courierWallet(limit: number): Promise<import("./types").CourierWallet> {
  return courierRequest(`${CONSOLE_PREFIX}/courier/wallet?limit=${limit}`);
}
