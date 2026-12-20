// Next.js freezes `headers()` into .next/routes-manifest.json during build,
// before the final HTML is emitted. Build-specific inline RSC/bootstrap script
// hashes therefore cannot be known inside next.config.ts. This postbuild step
// reads the generated HTML and injects the exact hashes into the frozen CSP,
// keeping script-src strict without 'unsafe-inline' and without nonces. Inline
// style attributes (only on framework-owned documents) are hashed the same way
// under `style-src 'unsafe-hashes'`.
import { createHash } from "node:crypto";
import { readFile, readdir, writeFile } from "node:fs/promises";
import path from "node:path";

const root = process.cwd();
const appDir = path.join(root, ".next", "server", "app");
const manifestPath = path.join(root, ".next", "routes-manifest.json");

async function htmlFiles(directory) {
  const entries = await readdir(directory, { withFileTypes: true });
  const files = [];
  for (const entry of entries) {
    const fullPath = path.join(directory, entry.name);
    if (entry.isDirectory()) {
      files.push(...(await htmlFiles(fullPath)));
    } else if (entry.name.endsWith(".html")) {
      files.push(fullPath);
    }
  }
  return files;
}

function inlineScriptHashes(html) {
  const hashes = [];
  const scriptTags = /<script(?![^>]*\bsrc=)[^>]*>([\s\S]*?)<\/script>/gi;
  for (const match of html.matchAll(scriptTags)) {
    const body = match[1];
    if (!body?.trim()) continue;
    const digest = createHash("sha256").update(body, "utf8").digest("base64");
    hashes.push(`'sha256-${digest}'`);
  }
  return hashes;
}

// Framework-owned pages (the built-in 404 and global-error documents) ship
// inline style attributes. They are hashed rather than allowed wholesale:
// `style-src` keeps `'self'` and gains `'unsafe-hashes'` plus the exact
// digests, which is the CSP mechanism for style attributes.
function inlineStyleHashes(html) {
  const hashes = [];
  const styleAttrs = /\sstyle="([^"]*)"/gi;
  for (const match of html.matchAll(styleAttrs)) {
    const value = match[1];
    if (!value?.trim()) continue;
    const digest = createHash("sha256").update(value, "utf8").digest("base64");
    hashes.push(`'sha256-${digest}'`);
  }
  return hashes;
}

const files = await htmlFiles(appDir);
if (files.length === 0) {
  throw new Error(`No generated App Router HTML found under ${appDir}`);
}

const hashSet = new Set();
const styleHashSet = new Set();
for (const file of files) {
  const html = await readFile(file, "utf8");
  for (const hash of inlineScriptHashes(html)) hashSet.add(hash);
  for (const hash of inlineStyleHashes(html)) styleHashSet.add(hash);
}
const hashes = [...hashSet].sort();
const styleHashes = [...styleHashSet].sort();
if (hashes.length === 0) {
  throw new Error("No inline script bodies found in generated HTML");
}

const manifest = JSON.parse(await readFile(manifestPath, "utf8"));
let updated = 0;
let removedUnsafeInline = false;

for (const group of manifest.headers ?? []) {
  // The courier surface is a static Flutter bundle, not framework HTML: its
  // scoped CSP (inline loader styles, blob workers) must survive verbatim.
  // Hash injection only applies to framework-owned documents.
  if (group.source === "/courier" || group.source.startsWith("/courier/")) {
    continue;
  }
  for (const header of group.headers ?? []) {
    if (String(header.key).toLowerCase() !== "content-security-policy") continue;
    const directives = String(header.value)
      .split(";")
      .map((part) => part.trim())
      .filter(Boolean);
    const scriptIndex = directives.findIndex((part) =>
      part.toLowerCase().startsWith("script-src "),
    );
    if (scriptIndex < 0) {
      throw new Error("Content-Security-Policy has no script-src directive");
    }
    const tokens = directives[scriptIndex].split(/\s+/).filter(Boolean);
    removedUnsafeInline ||= tokens.includes("'unsafe-inline'");
    const allowedOrigins = tokens.filter(
      (token) =>
        token === "'self'" ||
        token === "'unsafe-eval'" ||
        token === "'strict-dynamic'",
    );
    if (!allowedOrigins.includes("'self'")) allowedOrigins.unshift("'self'");
    directives[scriptIndex] = ["script-src", ...allowedOrigins, ...hashes].join(" ");

    const styleIndex = directives.findIndex((part) =>
      part.toLowerCase().startsWith("style-src "),
    );
    if (styleIndex >= 0) {
      const styleTokens = directives[styleIndex].split(/\s+/).filter(Boolean);
      removedUnsafeInline ||= styleTokens.includes("'unsafe-inline'");
      const styleOrigins = styleTokens.filter(
        (token) => token === "'self'" || token === "'unsafe-hashes'",
      );
      if (!styleOrigins.includes("'self'")) styleOrigins.unshift("'self'");
      if (styleHashes.length > 0 && !styleOrigins.includes("'unsafe-hashes'")) {
        styleOrigins.push("'unsafe-hashes'");
      }
      directives[styleIndex] = ["style-src", ...styleOrigins, ...styleHashes].join(" ");
    }

    header.value = `${directives.join("; ")};`;
    updated += 1;
  }
}

if (updated === 0) {
  throw new Error("No Content-Security-Policy header found in routes manifest");
}

await writeFile(manifestPath, `${JSON.stringify(manifest, null, 2)}\n`, "utf8");
console.log(`CSP_HASH_FILES=${files.length}`);
console.log(`CSP_INLINE_HASHES=${hashes.length}`);
console.log(`CSP_STYLE_HASHES=${styleHashes.length}`);
console.log(`CSP_HEADERS_UPDATED=${updated}`);
console.log(`CSP_UNSAFE_INLINE_REMOVED=${removedUnsafeInline}`);
