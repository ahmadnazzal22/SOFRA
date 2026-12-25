// Offline analysis of the built CSP vs the inline styles/scripts in the built HTML.
// Run from the isolated copy root: node artifacts/analyze-csp.mjs
import { createHash } from "node:crypto";
import { readFile, readdir } from "node:fs/promises";
import path from "node:path";

const root = process.cwd();
const appDir = path.join(root, ".next", "server", "app");
const manifest = JSON.parse(
  await readFile(path.join(root, ".next", "routes-manifest.json"), "utf8"),
);

async function htmlFiles(dir) {
  const out = [];
  for (const e of await readdir(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) out.push(...(await htmlFiles(p)));
    else if (e.name.endsWith(".html")) out.push(p);
  }
  return out;
}

const sha = (s) => `'sha256-${createHash("sha256").update(s, "utf8").digest("base64")}'`;

function decodeEntities(s) {
  return s
    .replace(/&quot;/g, '"')
    .replace(/&#39;|&apos;/g, "'")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&amp;/g, "&");
}

function directivesOf(value) {
  return value
    .split(";")
    .map((p) => p.trim())
    .filter(Boolean);
}

function tokensOf(directives, name) {
  const d = directives.find((x) => x.toLowerCase().startsWith(name + " "));
  return d ? d.split(/\s+/).slice(1) : [];
}

const globalGroup = manifest.headers.find((g) => g.source === "/:path*");
const csp = globalGroup.headers.find(
  (h) => h.key.toLowerCase() === "content-security-policy",
).value;
const dirs = directivesOf(csp);
const scriptTokens = tokensOf(dirs, "script-src");
const styleTokens = tokensOf(dirs, "style-src");
const styleHashes = new Set(styleTokens.filter((t) => t.startsWith("'sha256-")));
const scriptHashes = new Set(scriptTokens.filter((t) => t.startsWith("'sha256-")));

console.log("style-src tokens (non-hash):", styleTokens.filter((t) => !t.startsWith("'sha256-")).join(" "));
console.log("style hash count:", styleHashes.size, "script hash count:", scriptHashes.size);

const files = await htmlFiles(appDir);
let attrTotal = 0,
  attrRawCovered = 0,
  attrDecodedCovered = 0,
  styleElemTotal = 0,
  styleElemCovered = 0;
const problems = [];

for (const file of files) {
  const rel = path.relative(appDir, file).replaceAll("\\", "/");
  const html = await readFile(file, "utf8");
  for (const m of html.matchAll(/\sstyle="([^"]*)"/gi)) {
    const raw = m[1];
    if (!raw.trim()) continue;
    attrTotal++;
    const rawH = sha(raw);
    const decH = sha(decodeEntities(raw));
    const rawOk = styleHashes.has(rawH);
    const decOk = styleHashes.has(decH);
    if (rawOk) attrRawCovered++;
    if (decOk) attrDecodedCovered++;
    if (!decOk) {
      problems.push(
        `STYLE-ATTR not covered (browser-decoded value): ${rel} :: ${raw.slice(0, 90)}${raw.length > 90 ? "..." : ""} rawHashCovered=${rawOk}`,
      );
    }
  }
  for (const m of html.matchAll(/<style[^>]*>([\s\S]*?)<\/style>/gi)) {
    const body = m[1];
    if (!body.trim()) continue;
    styleElemTotal++;
    if (styleHashes.has(sha(body))) styleElemCovered++;
    else
      problems.push(
        `STYLE-ELEMENT not covered: ${rel} :: ${body.slice(0, 90)}...`,
      );
  }
  // inline scripts (no src) must be covered by script-src hashes or unsafe-inline
  const scriptUnsafeInline = scriptTokens.includes("'unsafe-inline'");
  let sTotal = 0,
    sCovered = 0;
  for (const m of html.matchAll(/<script(?![^>]*\bsrc=)[^>]*>([\s\S]*?)<\/script>/gi)) {
    const body = m[1];
    if (!body?.trim()) continue;
    sTotal++;
    if (scriptHashes.has(sha(body))) sCovered++;
    else if (!scriptUnsafeInline)
      problems.push(`SCRIPT not covered: ${rel} :: ${body.slice(0, 70)}...`);
  }
  if (rel.includes("error") || rel.includes("not-found") || sCovered !== sTotal) {
    console.log(`PAGE ${rel}: inlineScripts=${sTotal} covered=${sCovered} scriptUnsafeInline=${scriptUnsafeInline}`);
  }
}

console.log(`\nstyle attributes: ${attrTotal}, raw-hash covered: ${attrRawCovered}, browser-decoded covered: ${attrDecodedCovered}`);
console.log(`style elements: ${styleElemTotal}, covered: ${styleElemCovered}`);
console.log(`\nPROBLEMS (${problems.length}):`);
for (const p of problems) console.log(" - " + p);
