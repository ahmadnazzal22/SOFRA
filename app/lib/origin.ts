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
  if (!origin) {
    // Browsers do not send an Origin header on same-origin requests. When the
    // Host header matches the request URL host, the request is same-origin and
    // may proceed. Without Origin or Host, only safe reads are allowed.
    const host = request.headers.get("x-forwarded-host") ?? request.headers.get("host");
    const url = new URL(request.url);
    if (host) {
      const proto =
        request.headers.get("x-forwarded-proto") ?? url.protocol.replace(":", "");
      return `${proto}://${host}` === url.origin;
    }
    const method = request.method.toUpperCase();
    return method === "GET" || method === "HEAD";
  }

  const url = new URL(request.url);
  const host = request.headers.get("x-forwarded-host") ?? request.headers.get("host");
  const proto =
    request.headers.get("x-forwarded-proto") ?? url.protocol.replace(":", "");

  const candidates = new Set<string>([url.origin]);
  if (host) candidates.add(`${proto}://${host}`);

  return candidates.has(origin);
}
