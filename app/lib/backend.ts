/**
 * Server-side proxy helpers for the SOFRA HTTP API.
 * Imported only from Route Handlers — never from a client component.
 */

export function backendUrl(path: string, search = ""): URL {
  const base = (process.env.SOFRA_BACKEND_URL ?? "http://127.0.0.1:8002").replace(
    /\/+$/,
    "",
  );
  const query = search
    ? search.startsWith("?")
      ? search
      : `?${search}`
    : "";
  return new URL(`${base}/${path.replace(/^\/+/, "")}${query}`);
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
    if (error instanceof TypeError) {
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
