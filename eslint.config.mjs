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
    // Generated / third-party trees that are not application source. Without
    // these, a bare `eslint` run linted quality/node_modules and the Flutter
    // build output (95k findings) and the gate was meaningless.
    "quality/**",
    "mobile/**",
    "test-results/**",
    "playwright-report/**",
    ".worktrees/**",
    "backend/**",
    "lint.json",
  ]),
  {
    // Node helper/probe scripts are CommonJS; require() is correct there.
    files: ["**/*.cjs"],
    rules: { "@typescript-eslint/no-require-imports": "off" },
  },
]);

export default eslintConfig;
