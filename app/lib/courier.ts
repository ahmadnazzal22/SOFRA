/** Typed wrappers around the SOFRA courier API endpoints. */

import { clearTokens, getTokens, setTokens } from "./partner-session";
import type {
  CashSettlement,
  CodCollection,
  CourierAvailability,
  CourierDelivery,
  CourierOffer,
  CourierWallet,
  TokenResponse,
  UUID,
} from "./types";

const BASE_URL = (
  process.env.NEXT_PUBLIC_SOFRA_BACKEND_URL ?? "http://127.0.0.1:8002"
).replace(/\/+$/, "");

export interface FieldIssue {
  field: string;
  message: string;
}

export class CourierApiError extends Error {
  readonly status: number;
  readonly issues: FieldIssue[];

  constructor(message: string, status: number, issues: FieldIssue[] = []) {
    super(message);
    this.name = "CourierApiError";
    this.status = status;
    this.issues = issues;
  }

  get isNetworkError(): boolean {
    return this.status === 0;
  }
}

async function parseError(response: Response): Promise<CourierApiError> {
  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    /* no body */
  }
  const detail =
    payload && typeof payload === "object" && "detail" in payload
      ? (payload as { detail: unknown }).detail
      : null;
  if (typeof detail === "string") {
    return new CourierApiError(detail, response.status);
  }
  return new CourierApiError(response.statusText || "Request failed.", response.status);
}

async function send<T>(
  path: string,
  options: { method?: "GET" | "POST" | "PUT"; body?: unknown; auth?: boolean } = {},
): Promise<T> {
  const auth = options.auth ?? true;
  const tokens = auth ? getTokens() : null;

  const headers = new Headers();
  if (options.body !== undefined) headers.set("content-type", "application/json");
  if (tokens?.accessToken) headers.set("authorization", `Bearer ${tokens.accessToken}`);

  let response: Response;
  try {
    response = await fetch(`${BASE_URL}${path}`, {
      method: options.method ?? "GET",
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      cache: "no-store",
    });
  } catch {
    throw new CourierApiError("network", 0);
  }

  if (response.status === 401 && auth && tokens) {
    clearTokens();
    throw new CourierApiError("session expired", 401);
  }

  if (!response.ok) throw await parseError(response);

  try {
    return (await response.json()) as T;
  } catch {
    throw new CourierApiError("invalid-response", response.status);
  }
}

/** Courier login via username/password. No self-registration, no OTP. */
export async function courierLogin(
  username: string,
  password: string,
): Promise<TokenResponse> {
  const tokens = await send<TokenResponse>("/auth/courier/login", {
    method: "POST",
    auth: false,
    body: { username, password },
  });
  setTokens({
    accessToken: tokens.access_token,
    refreshToken: tokens.refresh_token,
    sessionId: tokens.session_id,
  });
  return tokens;
}

export function courierLogout(): Promise<void> {
  clearTokens();
  return Promise.resolve();
}

/** Current courier availability and wallet snapshot. */
export async function courierAvailability(): Promise<CourierAvailability> {
  return send<CourierAvailability>("/courier/availability");
}

/** Switch courier availability online/offline. */
export async function setCourierAvailability(
  status: "online" | "offline",
): Promise<CourierAvailability> {
  return send<CourierAvailability>("/courier/availability", {
    method: "PUT",
    body: { status },
  });
}

/** List available delivery offers for this courier. */
export async function courierOffers(limit = 20): Promise<CourierOffer[]> {
  return send<CourierOffer[]>(`/courier/offers?limit=${limit}`);
}

/** Accept a delivery offer. */
export async function acceptOffer(
  offerId: UUID,
): Promise<CourierDelivery> {
  return send<CourierDelivery>(`/courier/offers/${encodeURIComponent(offerId)}/accept`, {
    method: "POST",
  });
}

/** Reject a delivery offer. */
export async function rejectOffer(
  offerId: UUID,
): Promise<{ id: UUID; order_id: UUID; status: string; responded_at: string | null; redistributed: boolean; redistributed_courier_id: UUID | null }> {
  return send(`/courier/offers/${encodeURIComponent(offerId)}/reject`, {
    method: "POST",
  });
}

/** List deliveries assigned to this courier. */
export async function courierDeliveries(limit = 20): Promise<CourierDelivery[]> {
  return send<CourierDelivery[]>(`/courier/deliveries?limit=${limit}`);
}

/** Get a single delivery with tracking state. */
export async function courierDelivery(
  orderId: UUID,
): Promise<CourierDelivery> {
  return send<CourierDelivery>(`/orders/${encodeURIComponent(orderId)}/delivery`);
}

/** Record courier GPS location for an active delivery. */
export async function recordCourierLocation(
  orderId: UUID,
  latitude: number,
  longitude: number,
  accuracyM?: number,
): Promise<CourierDelivery> {
  return send<CourierDelivery>(`/orders/${encodeURIComponent(orderId)}/delivery/location`, {
    method: "POST",
    body: { latitude, longitude, accuracy_m: accuracyM },
  });
}

/** Mark a delivery as picked up. */
export async function pickupDelivery(
  orderId: UUID,
): Promise<CourierDelivery> {
  return send<CourierDelivery>(`/orders/${encodeURIComponent(orderId)}/delivery/pickup`, {
    method: "POST",
  });
}

/** Complete a delivery. */
export async function completeDelivery(
  orderId: UUID,
  reason?: string | null,
  proofType: "none" | "otp" | "signature" | "photo" = "none",
  proofReference?: string | null,
): Promise<CourierDelivery> {
  return send<CourierDelivery>(`/orders/${encodeURIComponent(orderId)}/delivery/complete`, {
    method: "POST",
    body: { reason, proof_type: proofType, proof_reference: proofReference },
  });
}

/** Courier wallet snapshot and transactions. */
export async function courierWallet(limit = 100): Promise<CourierWallet> {
  return send<CourierWallet>(`/courier/wallet?limit=${limit}`);
}

/** List COD collections due for this courier. */
export async function courierCodDue(limit = 50): Promise<CodCollection[]> {
  return send<CodCollection[]>(`/courier/cod/due?limit=${limit}`);
}

/** Record a COD cash collection. */
export async function recordCodCollection(
  orderId: UUID,
  amount: string,
  collectedAt?: string | null,
): Promise<CodCollection> {
  return send<CodCollection>("/courier/cod/collections", {
    method: "POST",
    body: { order_id: orderId, amount, collected_at: collectedAt },
  });
}

/** List cash settlements for this courier. */
export async function courierSettlements(): Promise<CashSettlement[]> {
  return send<CashSettlement[]>("/courier/settlements");
}

/** Declare a cash transfer (settlement). */
export async function createSettlement(
  amount: string,
  transferReference?: string | null,
  note?: string | null,
): Promise<CashSettlement> {
  return send<CashSettlement>("/courier/settlements", {
    method: "POST",
    body: {
      amount,
      transfer_reference: transferReference,
      note,
      idempotency_key: `sc-${Date.now()}`,
    },
  });
}
