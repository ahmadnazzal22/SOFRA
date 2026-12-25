import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

const eslintConfig = defineConfig([
  ...nextVitals,
  ...nextTs,
  // Override default ignores of eslint-config-next.
  globalIgnores([
    // Default ignores of eslint-config-next:
    ".next/**",
    "out/**",
    "build/**",
    "next-env.d.ts",
    // Playwright writes its HTML report and trace viewer here; the bundled
    // minified viewer JS must not be linted as application source.
    "e2e/artifacts/**",
    // The Flutter client is a separate Dart project; mobile/build/web and
    // mobile/.dart_tool hold compiled JavaScript, not dashboard source.
    "mobile/**",
  ]),
]);

export default eslintConfig;
