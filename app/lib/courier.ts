import { requestJson } from "./api";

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

export async function courierLogin(username: string, password: string): Promise<void> {
  await requestJson("/courier/login", {
    method: "POST",
    body: JSON.stringify({ phone_e164: username, password }),
  });
}

export async function courierLogout(): Promise<void> {
  await requestJson("/logout", { method: "POST" });
}

export async function courierOffers(limit: number): Promise<import("./types").CourierOffer[]> {
  return requestJson(`/courier/offers?limit=${limit}`);
}

export async function courierDeliveries(limit: number): Promise<import("./types").CourierDelivery[]> {
  return requestJson(`/courier/deliveries?limit=${limit}`);
}

export async function courierDelivery(orderId: string): Promise<import("./types").CourierDelivery> {
  return requestJson(`/orders/${encodeURIComponent(orderId)}/delivery`);
}

export async function acceptOffer(offerId: string): Promise<void> {
  await requestJson(`/courier/offers/${encodeURIComponent(offerId)}/accept`, {
    method: "POST",
  });
}

export async function rejectOffer(offerId: string): Promise<void> {
  await requestJson(`/courier/offers/${encodeURIComponent(offerId)}/reject`, {
    method: "POST",
  });
}

export async function courierWallet(limit: number): Promise<import("./types").CourierWallet> {
  return requestJson(`/courier/wallet?limit=${limit}`);
}
