/**
 * Query-string contract for the authenticated console relay.
 *
 * Only allow-listed parameters reach the backend. Finance reports and exports
 * take `start`/`end` (ISO-8601 datetimes); `from`/`to` are accepted as aliases
 * and normalized to the canonical pair. Supplying both forms with different
 * values is rejected rather than silently preferring one.
 */

const ALLOWED_QUERY_KEYS = new Set([
  "active",
  "brand_id",
  "customer_id",
  "end",
  "from",
  "limit",
  "offset",
  "phone",
  "q",
  "restaurant_id",
  "review_status",
  "search",
  "start",
  "status",
  "store_id",
  "to",
]);

const MAX_QUERY_VALUE_BYTES = 512;

// Explicit timezone (Z or offset) so a naive timestamp is never reinterpreted
// by the browser or the backend.
const ISO_DATETIME =
  /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/;

function resolveAlias(
  canonical: string | null,
  alias: string | null,
  canonicalName: string,
  aliasName: string,
): string | null | undefined {
  if (canonical !== null && alias !== null) {
    if (canonical !== alias) return undefined; // conflicting duplicate
    return canonical;
  }
  return canonical ?? alias;
}

function normalizeFinanceFilters(params: URLSearchParams): string | null {
  const start = resolveAlias(params.get("start"), params.get("from"), "start", "from");
  const end = resolveAlias(params.get("end"), params.get("to"), "end", "to");
  if (start === undefined || end === undefined) return null;
  for (const value of [start, end]) {
    if (value !== null && !ISO_DATETIME.test(value)) return null;
  }
  if (start !== null && end !== null && Date.parse(start) > Date.parse(end)) {
    return null;
  }
  const forwarded = new URLSearchParams(params);
  forwarded.delete("from");
  forwarded.delete("to");
  if (start !== null) forwarded.set("start", start);
  else forwarded.delete("start");
  if (end !== null) forwarded.set("end", end);
  else forwarded.delete("end");
  return forwarded.toString();
}

/**
 * Returns the query string to forward, or ``null`` when any parameter is
 * unsupported or invalid. ``root`` scopes the finance-specific rules so other
 * surfaces keep their own meaning for `from`/`to`.
 */
export function safeConsoleQuery(search: string, root: string): string | null {
  const source = new URLSearchParams(search);
  const forwarded = new URLSearchParams();
  for (const [key, value] of source) {
    if (!ALLOWED_QUERY_KEYS.has(key) || value.length > MAX_QUERY_VALUE_BYTES) {
      return null;
    }
    forwarded.append(key, value);
  }
  if (root === "finance") {
    const normalized = normalizeFinanceFilters(forwarded);
    if (normalized === null) return null;
    return normalized ? `?${normalized}` : "";
  }
  const serialized = forwarded.toString();
  return serialized ? `?${serialized}` : "";
}
