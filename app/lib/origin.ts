/**
 * Same-origin check for first-party BFF mutations.
 *
 * `new URL(request.url)` can carry an internal host (for example when Next is
 * started on a different bind address than the one the browser used), so the
 * forwarded/Host headers are the reliable source for the expected origin.
 * This still rejects cross-site requests: without a matching Origin, no write
 * is accepted.
 */
export function isSameOriginRequest(request: Request): boolean {
  const origin = request.headers.get("origin");
  if (!origin) return false;

  const url = new URL(request.url);
  const host = request.headers.get("x-forwarded-host") ?? request.headers.get("host");
  const proto =
    request.headers.get("x-forwarded-proto") ?? url.protocol.replace(":", "");

  const candidates = new Set<string>([url.origin]);
  if (host) candidates.add(`${proto}://${host}`);

  return candidates.has(origin);
}
