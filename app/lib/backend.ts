/**
 * Server-side proxy helpers for the SOFRA HTTP API.
 * Imported only from Route Handlers — never from a client component.
 */

const DEFAULT_BACKEND_URL = "http://127.0.0.1:8002";

/**
 * Raised when the backend address itself is missing/invalid configuration.
 * Routes map this to the same stable 502 as an unreachable upstream, so a
 * deployment misconfiguration never leaks a raw 500 to the browser.
 */
export class BackendConfigError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "BackendConfigError";
  }
}

function resolveBackendBase(): string {
  const configured = process.env.SOFRA_BACKEND_URL;
  if (configured) {
    return configured.replace(/\/+$/, "");
  }
  // localhost معطل في Production: يجب تكوين SOFRA_BACKEND_URL صراحة.
  if (process.env.NODE_ENV === "production") {
    throw new BackendConfigError(
      "SOFRA_BACKEND_URL must be set in production. Localhost fallback (http://127.0.0.1:8002) is only valid for local development.",
    );
  }
  return DEFAULT_BACKEND_URL;
}

export function backendUrl(path: string, search = ""): URL {
  const base = resolveBackendBase();
  const query = search
    ? search.startsWith("?")
      ? search
      : `?${search}`
    : "";
  return new URL(`${base}/${path.replace(/^\/+/, "")}${query}`);
}

/** Verify that the backend URL is configured and reachable (non-blocking). */
export async function verifyBackendConnectivity(): Promise<{
  ok: boolean;
  url: string;
  error?: string;
}> {
  const base = resolveBackendBase();
  try {
    const response = await fetch(new URL("/health", base), {
      method: "GET",
      cache: "no-store",
      redirect: "manual",
      signal: AbortSignal.timeout(5_000),
    });
    return { ok: response.ok, url: base, error: response.ok ? undefined : `HTTP ${response.status}` };
  } catch (error) {
    return {
      ok: false,
      url: base,
      error: error instanceof Error ? error.message : "Unknown error",
    };
  }
}

export const UNAVAILABLE =
  "كتالوج المطاعم غير متاح حالياً. حاول مرة أخرى بعد قليل.";

export async function proxyJson(
  path: string,
  search: string,
  options: { allowNotFound?: boolean } = {},
): Promise<Response> {
  try {
    const upstream = await fetch(backendUrl(path, search), {
      headers: { accept: "application/json" },
      cache: "no-store",
      redirect: "manual",
    });
    if (options.allowNotFound && upstream.status === 404) {
      return Response.json(null, {
        status: 200,
        headers: { "cache-control": "no-store" },
      });
    }
    const body = await upstream.arrayBuffer();
    return new Response(body, {
      status: upstream.status,
      headers: {
        "content-type":
          upstream.headers.get("content-type") ?? "application/json",
        "cache-control": "no-store",
      },
    });
  } catch (error) {
    if (error instanceof TypeError || error instanceof BackendConfigError) {
      return Response.json({ detail: UNAVAILABLE }, { status: 502 });
    }
    throw error;
  }
}

const ALLOWED_SEARCH_KEYS = [
  "q",
  "latitude",
  "longitude",
  "radius_m",
  "limit",
  "city",
  "district",
  "browse",
  "max_price",
  "price_currency",
] as const;

/** Whitelists query parameters before forwarding them to the backend. */
export function filteredSearch(requestUrl: URL): string {
  const forwarded = new URLSearchParams();
  for (const key of ALLOWED_SEARCH_KEYS) {
    const value = requestUrl.searchParams.get(key);
    if (value !== null && value !== "") forwarded.set(key, value);
  }
  return forwarded.toString();
}
