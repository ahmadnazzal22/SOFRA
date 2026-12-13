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
  // Official App Router option: emit integrity hashes for Next's own scripts so
  // script-src no longer needs 'unsafe-inline' (see dist/docs CSP guide).
  experimental: {
    sri: { algorithm: "sha384" },
  },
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
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
