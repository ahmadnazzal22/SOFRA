import { cookies } from "next/headers";
import { isSameOriginRequest } from "@/app/lib/origin";
import {
  ACCESS_COOKIE,
  ACCESS_MAX_AGE,
  REFRESH_COOKIE,
  REFRESH_MAX_AGE,
  sessionCookieOptions,
} from "@/app/lib/session-cookies";
import {
  BackendUnavailableError,
  backendFailure,
  callBackend,
  invalidOrigin,
  isRecord,
  serviceUnavailable,
} from "@/app/lib/upstream";

type RouteContext = { params: Promise<{ path: string[] }> };

/** Only backend areas the first-party console actually uses may be relayed. */
const ALLOWED_ROOT_SEGMENTS = new Set([
  "admin",
  "assistant",
  "auth",
  "branches",
  "brands",
  "catalog",
  "courier",
  "delivery",
  "delivery-zones",
  "finance",
  "loyalty",
  "orders",
  "promotions",
  "stores",
]);

/**
 * Query strings are an allowlist too: a caller must not be able to smuggle a
 * backend-only switch (`dry_run`, `bypass_*`, …) through the BFF.
 */
const ALLOWED_QUERY_KEYS = new Set([
  "active",
  "brand_id",
  "customer_id",
  "from",
  "limit",
  "offset",
  "phone",
  "q",
  "restaurant_id",
  "review_status",
  "search",
  "status",
  "store_id",
  "to",
]);

/** Contract headers required by order creation/quote guards. */
const FORWARDED_HEADERS = [
  "idempotency-key",
  "x-expected-order-total",
  "x-quote-fingerprint",
  "x-quote-expires-at",
] as const;

const MAX_PATH_SEGMENTS = 12;
const MAX_BODY_BYTES = 256 * 1024;
const MAX_HEADER_BYTES = 512;

function safePath(path: string[]): string | null {
  if (path.length === 0 || path.length > MAX_PATH_SEGMENTS) return null;
  if (!ALLOWED_ROOT_SEGMENTS.has(path[0])) return null;
  for (const segment of path) {
    if (
      segment.length === 0 ||
      segment.length > 128 ||
      segment === "." ||
      segment === ".." ||
      !/^[A-Za-z0-9][A-Za-z0-9._~-]*$/.test(segment)
    ) {
      return null;
    }
  }
  return path.join("/");
}

function safeQuery(search: string): string | null {
  const source = new URLSearchParams(search);
  const forwarded = new URLSearchParams();
  for (const [key, value] of source) {
    if (!ALLOWED_QUERY_KEYS.has(key) || value.length > MAX_HEADER_BYTES) return null;
    forwarded.append(key, value);
  }
  const serialized = forwarded.toString();
  return serialized ? `?${serialized}` : "";
}

function tokenPayload(value: unknown): value is {
  access_token: string;
  refresh_token: string;
} {
  if (!isRecord(value)) return false;
  return (
    typeof value.access_token === "string" &&
    typeof value.refresh_token === "string"
  );
}

/**
 * A rotated refresh token may only be used once. A page load can fire several
 * `/auth/me` calls at the same time (session check + conversation bootstrap);
 * without this map the first rotates the token and every other call fails and
 * deletes the session, which logs the customer out after a short idle. The
 * in-flight call is shared, so concurrent requests reuse one rotation.
 */
const refreshInFlight = new Map<
  string,
  Promise<Awaited<ReturnType<typeof callBackend>>>
>();

function responseHeaders(source: Headers): Headers {
  const headers = new Headers();
  for (const name of ["content-type", "content-disposition"]) {
    const value = source.get(name);
    if (value && value.length <= MAX_HEADER_BYTES) headers.set(name, value);
  }
  return headers;
}

function relayResponse(
  result: Awaited<ReturnType<typeof callBackend>>,
): Response {
  if (!result.ok || !result.parsed) return backendFailure(result);
  if (result.payload === null) {
    return new Response(null, { status: result.status, headers: responseHeaders(result.headers) });
  }
  return Response.json(result.payload, {
    status: result.status,
    headers: responseHeaders(result.headers),
  });
}

async function relay(request: Request, context: RouteContext) {
  if (
    request.method !== "GET" &&
    request.method !== "HEAD" &&
    !isSameOriginRequest(request)
  ) {
    return invalidOrigin();
  }

  const { path } = await context.params;
  const backendPath = safePath(path);
  if (backendPath === null) {
    return Response.json({ detail: "Unsupported request path." }, { status: 404 });
  }
  const query = safeQuery(new URL(request.url).search);
  if (query === null) {
    return Response.json({ detail: "Unsupported query parameter." }, { status: 400 });
  }

  const declaredLength = Number(request.headers.get("content-length") ?? "0");
  if (Number.isFinite(declaredLength) && declaredLength > MAX_BODY_BYTES) {
    return Response.json({ detail: "Request body is too large." }, { status: 413 });
  }

  const cookieStore = await cookies();
  let accessToken = cookieStore.get(ACCESS_COOKIE)?.value;
  const refreshToken = cookieStore.get(REFRESH_COOKIE)?.value;
  if (!accessToken && !refreshToken) {
    return Response.json({ detail: "Authentication required." }, { status: 401 });
  }

  const method = request.method;
  let body: ArrayBuffer | undefined;
  if (method !== "GET" && method !== "HEAD") {
    body = await request.arrayBuffer();
    if (body.byteLength > MAX_BODY_BYTES) {
      return Response.json({ detail: "Request body is too large." }, { status: 413 });
    }
  }

  // Contract headers the API requires on writes (idempotency, quote guards)
  // must reach the backend; the relay is an allowlist, not a blind proxy.
  const forwarded: Record<string, string> = {};
  for (const name of FORWARDED_HEADERS) {
    const value = request.headers.get(name);
    if (value && value.length <= MAX_HEADER_BYTES) forwarded[name] = value;
  }

  // The local model needs far longer than the 10 s default. Only the chat turn
  // gets the longer bound; every other relay keeps the short timeout.
  const timeoutMs = backendPath === "assistant/chat" ? 90_000 : 10_000;

  const forward = (token: string) =>
    callBackend(`${backendPath}${query}`, {
      method,
      headers: {
        authorization: `Bearer ${token}`,
        accept: "application/json",
        ...forwarded,
        ...(body
          ? {
              "content-type":
                request.headers.get("content-type") ?? "application/json",
            }
          : {}),
      },
      signal: AbortSignal.timeout(timeoutMs),
      ...(body ? { body } : {}),
    });

  try {
    let upstream: Awaited<ReturnType<typeof callBackend>> | null = null;
    if (accessToken) upstream = await forward(accessToken);

    if ((!upstream || upstream.status === 401) && refreshToken) {
      let refresh: Awaited<ReturnType<typeof callBackend>>;
      try {
        let pending = refreshInFlight.get(refreshToken);
        if (!pending) {
          pending = callBackend("/auth/refresh", {
            method: "POST",
            headers: { "content-type": "application/json", accept: "application/json" },
            body: JSON.stringify({ refresh_token: refreshToken }),
          }).finally(() => {
            refreshInFlight.delete(refreshToken);
          });
          refreshInFlight.set(refreshToken, pending);
        }
        refresh = await pending;
      } catch (error) {
        if (error instanceof BackendUnavailableError) return serviceUnavailable();
        throw error;
      }

      if (refresh.ok && tokenPayload(refresh.payload)) {
        accessToken = refresh.payload.access_token;
        cookieStore.set(
          ACCESS_COOKIE,
          accessToken,
          sessionCookieOptions(ACCESS_MAX_AGE),
        );
        cookieStore.set(
          REFRESH_COOKIE,
          refresh.payload.refresh_token,
          sessionCookieOptions(REFRESH_MAX_AGE),
        );
        upstream = await forward(accessToken);
      } else {
        cookieStore.delete(ACCESS_COOKIE);
        cookieStore.delete(REFRESH_COOKIE);
        if (refresh.status >= 500) return backendFailure(refresh);
        return Response.json(
          { detail: "Your session has expired. Sign in again." },
          { status: 401 },
        );
      }
    }

    if (!upstream) {
      return Response.json({ detail: "Authentication required." }, { status: 401 });
    }
    return relayResponse(upstream);
  } catch (error) {
    if (error instanceof BackendUnavailableError) return serviceUnavailable();
    throw error;
  }
}

export const GET = relay;
export const POST = relay;
export const PUT = relay;
export const PATCH = relay;
export const DELETE = relay;
