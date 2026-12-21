import type { NextConfig } from "next";

// The bundled Next.js guide documents experimental SRI as the hash-based CSP
// path that keeps static rendering. SRI hashes external chunks; inline RSC and
// bootstrap scripts are hashed after the build by scripts/patch-csp-hashes.mjs,
// which injects the build-specific values into the frozen routes manifest.
// This keeps script-src strict without 'unsafe-inline' and without nonces.
// Inline style props were also refactored to stylesheet rules. 'unsafe-eval'
// remains dev-only for React's development diagnostics.
// `upgrade-insecure-requests` is intentionally omitted so loopback verification
// and local development keep working over plain HTTP. HSTS is opt-in for the
// same reason: a TLS-terminating proxy should set it on the HTTPS response.
const isDev = process.env.NODE_ENV === "development";
const enableHsts = process.env.SOFRA_ENABLE_HSTS === "1";
const contentSecurityPolicy = [
  "default-src 'self'",
  // In dev, Next injects inline bootstrap/RSC scripts that cannot be hashed
  // ahead (postbuild hash patching only runs on production builds). Without
  // 'unsafe-inline' in dev those scripts are blocked, React never hydrates,
  // and pages like /manage stay on their server-rendered loading screen.
  // Production keeps the strict hash-based policy.
  `script-src 'self'${isDev ? " 'unsafe-inline' 'unsafe-eval'" : ""}`,
  `style-src 'self'${isDev ? " 'unsafe-inline'" : ""}`,
  "img-src 'self' blob: data:",
  "font-src 'self'",
  "connect-src 'self'",
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join("; ");

const nextConfig: NextConfig = {
  // ZAP 10037: Next.js adds X-Powered-By by default; opt out (official config).
  poweredByHeader: false,
  // ZAP 10038/10020/10021: one global rule matches every page and asset,
  // including '/' (see the documented '/:path*' zero-or-more matcher).
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "Content-Security-Policy", value: contentSecurityPolicy },
          { key: "X-Frame-Options", value: "DENY" },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          {
            key: "Permissions-Policy",
            // The customer journey asks for the delivery location and offers
            // voice dictation, so those two are allowed for this origin only.
            value: "camera=(), microphone=(self), geolocation=(self)",
          },
          ...(enableHsts
            ? [
                {
                  key: "Strict-Transport-Security",
                  value: "max-age=31536000; includeSubDomains",
                },
              ]
            : []),
        ],
      },
      {
        // The courier surface is a static Flutter web bundle served from
        // public/courier. Its index.html has no inline script/style (the
        // loader is the external flutter_bootstrap.js), so script-src needs
        // no 'unsafe-inline'. CanvasKit compiles WebAssembly at startup,
        // which requires 'wasm-unsafe-eval' — the narrow token that still
        // blocks JS eval (flutter/flutter#127658). 'unsafe-inline' remains
        // in style-src only: the Flutter engine injects <style> elements
        // at runtime, which hashes/'unsafe-hashes' cannot cover
        // (flutter/flutter#86553). Calls the loopback backend directly.
        source: "/courier",
        headers: [
          {
            key: "Content-Security-Policy",
            value: [
              "default-src 'self'",
              "script-src 'self' 'wasm-unsafe-eval' blob: 'unsafe-inline'",
              "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
              "img-src 'self' blob: data: https:",
              "font-src 'self' data: https://fonts.gstatic.com",
              "connect-src 'self' http://127.0.0.1:8002 https://*.openstreetmap.org https://fonts.gstatic.com",
              "worker-src 'self' blob:",
              "object-src 'none'",
              "base-uri 'self'",
              "form-action 'self'",
              "frame-ancestors 'none'",
            ].join("; "),
          },
        ],
      },
      {
        // The admin console is a Next.js server-rendered page whose inline
        // RSC/bootstrap scripts cannot all be covered by static hash patching.
        // 'unsafe-inline' is required for React hydration on this route only;
        // the global strict policy remains for every other path.
        source: "/admin/:path*",
        headers: [
          {
            key: "Content-Security-Policy",
            value: [
              "default-src 'self'",
              "script-src 'self' 'unsafe-inline'",
              "style-src 'self' 'unsafe-inline'",
              "img-src 'self' blob: data:",
              "font-src 'self'",
              "connect-src 'self'",
              "object-src 'none'",
              "base-uri 'self'",
              "form-action 'self'",
              "frame-ancestors 'none'",
            ].join("; "),
          },
        ],
      },
      {
        source: "/courier/:path*",
        headers: [
          {
            key: "Content-Security-Policy",
            value: [
              "default-src 'self'",
              "script-src 'self' 'wasm-unsafe-eval' blob: 'unsafe-inline'",
              "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
              "img-src 'self' blob: data: https:",
              "font-src 'self' data: https://fonts.gstatic.com",
              "connect-src 'self' http://127.0.0.1:8002 https://*.openstreetmap.org https://fonts.gstatic.com",
              "worker-src 'self' blob:",
              "object-src 'none'",
              "base-uri 'self'",
              "form-action 'self'",
              "frame-ancestors 'none'",
            ].join("; "),
          },
        ],
      },
    ];
  },
  /* config options here */
  cacheComponents: true,
  partialPrefetching: true,
  allowedDevOrigins: ["127.0.0.1"],
  // The customer journey now lives inside the conversation; retired entry
  // points keep working by pointing at it instead of 404-ing.
  async redirects() {
    return ["/restaurants", "/restaurants/:path*", "/assistant", "/cart", "/orders"].map(
      (source) => ({ source, destination: "/", permanent: false }),
    );
  },
  // The courier surface is the original Flutter app built for web
  // (mobile/build/web, exposed at public/courier). Its entry document is
  // served at /courier/ while its assets resolve under /courier/*.
  async rewrites() {
    const backend = (process.env.SOFRA_BACKEND_URL ?? "http://127.0.0.1:8002").replace(/\/+$/, "");
    return [
      { source: "/courier", destination: "/courier/index.html" },
      { source: "/courier/", destination: "/courier/index.html" },
      // The restored partner dashboard calls the backend with bearer tokens
      // from the browser. Proxying its API prefix same-origin keeps the
      // strict app CSP (connect-src 'self') intact in every deployment.
      { source: "/partner-api/:path*", destination: `${backend}/:path*` },
    ];
  },
  };

export default nextConfig;
