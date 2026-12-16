import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";

/**
 * Optimistic session gate for the customer application and the /manage shells.
 *
 * Presence of a session cookie only decides whether a shell may render. Real
 * authorization — including admin roles, store scope and step-up MFA — is
 * always enforced by the backend on every BFF call. This proxy never grants
 * permissions; it only avoids painting a protected shell for a signed-out
 * browser.
 */
const ACCESS_COOKIE = "sofra_access";
const REFRESH_COOKIE = "sofra_refresh";
const PUBLIC_PATHS = ["/signin"];
// Surfaces that own their sign-in form (admin username+MFA, partner
// workspace). They render their shell signed-out like /manage always did;
// the backend enforces real authorization on every BFF call.
// The courier surface is the Flutter web build under /courier; it owns its
// own sign-in (courier phone + password) the same way the shells above do.
const SHELL_PREFIXES = ["/manage", "/admin", "/restaurant", "/courier"];

/**
 * Next's redirect helper does not set Content-Type on the 307 body (ZAP 10019).
 * The body is plain text, so declare it explicitly on both session redirects.
 */
function redirectTo(destination: URL) {
  const response = NextResponse.redirect(destination);
  response.headers.set("content-type", "text/plain; charset=utf-8");
  return response;
}

/** Only same-origin absolute paths are followed after sign-in. */
function safeNext(value: string | null, request: NextRequest): string {
  if (!value || !value.startsWith("/")) return "/";
  try {
    const destination = new URL(value, request.url);
    if (destination.origin !== request.nextUrl.origin) return "/";
    if (destination.pathname.startsWith(PUBLIC_PATHS[0])) return "/";
    return `${destination.pathname}${destination.search}`;
  } catch {
    return "/";
  }
}

export function proxy(request: NextRequest) {
  const { pathname, search } = request.nextUrl;
  const isManageShell = SHELL_PREFIXES.some(
    (prefix) => pathname === prefix || pathname.startsWith(`${prefix}/`),
  );
  const isPublic = PUBLIC_PATHS.some(
    (path) => pathname === path || pathname.startsWith(`${path}/`),
  );

  const authenticated = Boolean(
    request.cookies.get(ACCESS_COOKIE)?.value ||
      request.cookies.get(REFRESH_COOKIE)?.value,
  );

  // The design review surface renders the UI components with sample states and
  // no account data; it must stay reachable before sign-in is available.
  if (pathname === "/preview" || pathname.startsWith("/preview/")) {
    return NextResponse.next();
  }

  // The admin console owns its own login surface and must render it for a
  // signed-out browser so the admin can sign in. Redirecting /manage to the
  // customer /signin (which expects only a customer account) made the admin
  // login unreachable. Real authorization is enforced by the backend on
  // every BFF call, so rendering the shell grants nothing.
  if (isManageShell) {
    return NextResponse.next();
  }

  if (isPublic) {
    if (authenticated) {
      const requested = safeNext(request.nextUrl.searchParams.get("next"), request);
      return redirectTo(new URL(requested, request.url));
    }
    return NextResponse.next();
  }

  if (authenticated) return NextResponse.next();

  const destination = new URL(PUBLIC_PATHS[0], request.url);
  if (pathname !== "/") destination.searchParams.set("next", `${pathname}${search}`);
  return redirectTo(destination);
}

export const config = {
  matcher: [
    // `/api` is public at the transport layer: each BFF route authenticates
    // itself. Everything else, including `/manage*`, gets the shell gate above.
    "/((?!api|partner-api|_next/static|_next/image|favicon.ico|.*\\.(?:svg|png|jpg|jpeg|webp|gif|woff|woff2)$).*)",
  ],
};
