/**
 * Server-side helpers for calling the FastAPI backend from Route Handlers.
 *
 * Every BFF route needs the same three things, and getting one of them wrong is
 * what produced the original "Unexpected token 'I', \"Internal S...\"" 500s:
 *
 * 1. read the body as text and parse it defensively — a crashed upstream answers
 *    with plain text, and `response.json()` throws on that;
 * 2. never forward a 5xx body verbatim: upstream stack traces and internal
 *    messages stay on the server, the caller gets a stable 502;
 * 3. preserve FastAPI's `detail`, including the sanitised 422 *array* shape
 *    (`[{type, loc, msg}]`) so the UI can map it to fields.
 */

import { BackendConfigError, backendUrl } from "./backend";

/** Stable, translatable key returned for any upstream 5xx. */
export const SERVICE_UNAVAILABLE = "SOFRA service is unavailable.";
/** Stable, translatable key for an unreadable upstream body. */
export const INVALID_RESPONSE = "Invalid response from the service.";
export const INVALID_JSON_BODY = "Invalid JSON body.";
export const INVALID_ORIGIN = "Invalid request origin.";

export type BackendResult = {
  status: number;
  ok: boolean;
  /** Parsed JSON body, or `null` when the body was empty or not JSON. */
  payload: unknown;
  /** False when a non-empty body could not be parsed as JSON. */
  parsed: boolean;
  /** Response headers, kept for allowlisted BFF response metadata. */
  headers: Headers;
};

/** Raised when the backend cannot be reached at all (DNS, refused, timeout). */
export class BackendUnavailableError extends Error {
  constructor() {
    super(SERVICE_UNAVAILABLE);
    this.name = "BackendUnavailableError";
  }
}

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

/** مهلة افتراضية للطلب الصادر إلى الباكند (ملي ثانية)، قابلة للضبط عبر SOFRA_BACKEND_TIMEOUT_MS. */
export const DEFAULT_BACKEND_TIMEOUT_MS = 10_000;

function resolveTimeoutMs(init: RequestInit): number | undefined {
  if (init.signal) {
    return undefined;
  }
  const configured = process.env.SOFRA_BACKEND_TIMEOUT_MS;
  if (configured !== undefined && configured !== "") {
    const parsed = Number(configured);
    return Number.isFinite(parsed) && parsed > 0 ? parsed : DEFAULT_BACKEND_TIMEOUT_MS;
  }
  return DEFAULT_BACKEND_TIMEOUT_MS;
}

export async function callBackend(
  path: string,
  init: RequestInit,
): Promise<BackendResult> {
  let response: Response;
  try {
    response = await fetch(backendUrl(path), {
      ...init,
      cache: "no-store",
      redirect: "manual",
      // Every BFF call is bounded: an upstream that hangs must not hold a Next
      // worker (or the user's request) open indefinitely.
      signal: init.signal ?? AbortSignal.timeout(resolveTimeoutMs(init) ?? DEFAULT_BACKEND_TIMEOUT_MS),
    });
  } catch (error) {
    if (
      error instanceof TypeError ||
      error instanceof BackendConfigError ||
      (error instanceof Error && ["TimeoutError", "AbortError"].includes(error.name))
    ) {
      throw new BackendUnavailableError();
    }
    throw error;
  }

  let text = "";
  try {
    text = await response.text();
  } catch {
    return {
      status: response.status,
      ok: response.ok,
      payload: null,
      parsed: false,
      headers: response.headers,
    };
  }
  if (text.trim() === "") {
    return {
      status: response.status,
      ok: response.ok,
      payload: null,
      parsed: true,
      headers: response.headers,
    };
  }
  try {
    return {
      status: response.status,
      ok: response.ok,
      payload: JSON.parse(text) as unknown,
      parsed: true,
      headers: response.headers,
    };
  } catch {
    // Plain-text bodies are never forwarded: their contents may be internal.
    return {
      status: response.status,
      ok: response.ok,
      payload: null,
      parsed: false,
      headers: response.headers,
    };
  }
}

/** Turn a failed backend call into the response the browser should receive. */
export function backendFailure(result: BackendResult): Response {
  if (result.status >= 500) {
    return Response.json({ detail: SERVICE_UNAVAILABLE }, { status: 502 });
  }

  const detail = isRecord(result.payload) ? result.payload.detail : undefined;
  if (detail !== undefined && detail !== null) {
    return Response.json({ detail }, { status: result.status });
  }

  const status = result.status >= 400 ? result.status : 502;
  return Response.json({ detail: INVALID_RESPONSE }, { status });
}

export function serviceUnavailable(): Response {
  return Response.json({ detail: SERVICE_UNAVAILABLE }, { status: 502 });
}

export function invalidJsonBody(): Response {
  return Response.json({ detail: INVALID_JSON_BODY }, { status: 400 });
}

export function invalidOrigin(): Response {
  return Response.json({ detail: INVALID_ORIGIN }, { status: 403 });
}

export function validationFailure(detail: string): Response {
  return Response.json({ detail }, { status: 422 });
}
