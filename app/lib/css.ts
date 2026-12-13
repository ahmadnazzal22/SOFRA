/**
 * The stylesheet pipeline in this app flattens `*.module.css` into global CSS,
 * so class names are namespaced by prefix instead of by the bundler.
 * `cssNamespace("hdr-").header` → `"hdr-header"`, matching `.hdr-header` in CSS.
 */
export function cssNamespace(prefix: string): Record<string, string> {
  return new Proxy(
    {},
    {
      get: (_target, key) => (typeof key === "string" ? `${prefix}${key}` : ""),
    },
  ) as Record<string, string>;
}
