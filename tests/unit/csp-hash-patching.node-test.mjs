import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { test } from "node:test";

import {
  collectHashes,
  decodeAttributeValue,
  inlineScriptHashes,
  inlineStyleElementHashes,
  inlineStyleHashes,
  patchRoutesManifest,
} from "../../scripts/patch-csp-hashes.mjs";

const sha = (value) =>
  `'sha256-${createHash("sha256").update(value, "utf8").digest("base64")}'`;

const FRAMEWORK_CSP =
  "default-src 'self'; script-src 'self' 'unsafe-inline' 'unsafe-eval'; " +
  "style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'self'";

const COURIER_CSP =
  "default-src 'self'; script-src 'self' 'wasm-unsafe-eval' blob: 'unsafe-inline'; " +
  "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com";

function manifestFixture() {
  return {
    headers: [
      {
        source: "/:path*",
        headers: [{ key: "Content-Security-Policy", value: FRAMEWORK_CSP }],
      },
      {
        source: "/courier",
        headers: [{ key: "Content-Security-Policy", value: COURIER_CSP }],
      },
      {
        source: "/courier/:path*",
        headers: [{ key: "Content-Security-Policy", value: COURIER_CSP }],
      },
    ],
  };
}

function directive(csp, name) {
  return csp
    .split(";")
    .map((part) => part.trim())
    .find((part) => part.startsWith(`${name} `));
}

test("decodes named, decimal and hex HTML entities", () => {
  assert.equal(decodeAttributeValue("color:&quot;red&quot;"), 'color:"red"');
  assert.equal(decodeAttributeValue("a&amp;b"), "a&b");
  assert.equal(decodeAttributeValue("&#39;x&#x27;"), "'x'");
  assert.equal(decodeAttributeValue("&#10;"), "\n");
  assert.equal(decodeAttributeValue("&nbsp;"), "\u00a0");
});

test("leaves unknown entities and plain text untouched", () => {
  assert.equal(decodeAttributeValue("&bogus; &without-semicolon"), "&bogus; &without-semicolon");
  assert.equal(decodeAttributeValue("plain-value"), "plain-value");
});

test("hashes the decoded value of every style attribute", () => {
  const html =
    '<div style="color:red;background:&quot;blue&quot;"></div>' +
    "<span style='ignored'></span>" +
    '<p style="margin:0">x</p>' +
    '<i style="">empty</i>';
  const hashes = inlineStyleHashes(html);
  assert.deepEqual(hashes, [
    sha('color:red;background:"blue"'),
    sha("margin:0"),
  ]);
});

test("entity decoding is what makes the attribute hash match the DOM", () => {
  const html = '<div style="content:&quot;x&quot;"></div>';
  const [hash] = inlineStyleHashes(html);
  assert.equal(hash, sha('content:"x"'));
  assert.notEqual(hash, sha('content:&quot;x&quot;'));
});

test("hashes every non-empty <style> element body", () => {
  const html =
    "<style>body{color:red}</style>" +
    '<style data-next-hide-fouc="true">.x{display:none}</style>' +
    "<style>  </style>";
  const hashes = inlineStyleElementHashes(html);
  assert.deepEqual(hashes.sort(), [
    sha("body{color:red}"),
    sha(".x{display:none}"),
  ].sort());
});

test("collects and de-duplicates hashes across documents", () => {
  const page = '<script>console.log(1)</script><style>a{}</style>';
  const other = '<script>console.log(1)</script><div style="color:red"></div>';
  const { scriptHashes, styleHashes } = collectHashes([page, other]);
  assert.deepEqual(scriptHashes, [sha("console.log(1)")]);
  assert.deepEqual(styleHashes.sort(), [sha("a{}"), sha("color:red")].sort());
});

test("patch injects hashes, removes unsafe-inline and leaves courier verbatim", () => {
  const manifest = manifestFixture();
  const scriptHashes = [sha("s1"), sha("s2")];
  const styleHashes = [sha("st1")];
  const result = patchRoutesManifest(manifest, { scriptHashes, styleHashes });
  assert.equal(result.updated, 1);
  assert.equal(result.removedUnsafeInline, true);

  const csp = manifest.headers[0].headers[0].value;
  const script = directive(csp, "script-src");
  assert.match(script, /'self'/);
  assert.match(script, /'unsafe-eval'/);
  for (const hash of scriptHashes) assert.ok(script.includes(hash), hash);
  assert.ok(!script.includes("'unsafe-inline'"));

  const style = directive(csp, "style-src");
  assert.match(style, /'self'/);
  assert.match(style, /'unsafe-hashes'/);
  assert.ok(style.includes(styleHashes[0]));
  assert.ok(!style.includes("'unsafe-inline'"));

  for (const group of manifest.headers.slice(1)) {
    assert.equal(group.headers[0].value, COURIER_CSP);
  }
});

test("rerunning the patch is idempotent (no duplicate or corrupt headers)", () => {
  const once = manifestFixture();
  patchRoutesManifest(once, { scriptHashes: [sha("s1")], styleHashes: [sha("st1")] });
  const twice = structuredClone(once);
  patchRoutesManifest(twice, { scriptHashes: [sha("s1")], styleHashes: [sha("st1")] });
  assert.deepEqual(twice, once);

  const csp = twice.headers[0].headers[0].value;
  assert.equal((csp.match(/sha256-/g) ?? []).length, 2);
  assert.ok(!csp.includes(";;"));
  assert.ok(csp.endsWith(";"));
  assert.equal(csp, csp.trim());
});

test("stale hashes from a previous run are replaced, never accumulated", () => {
  const manifest = manifestFixture();
  manifest.headers[0].headers[0].value = manifest.headers[0].headers[0].value.replace(
    "script-src 'self'",
    `script-src 'self' ${sha("stale")}`,
  );
  patchRoutesManifest(manifest, { scriptHashes: [sha("fresh")], styleHashes: [] });
  const csp = manifest.headers[0].headers[0].value;
  assert.ok(!csp.includes(sha("stale")));
  assert.ok(csp.includes(sha("fresh")));
  assert.equal((csp.match(/sha256-/g) ?? []).length, 1);
});

test("never weakens the policy: no unsafe-inline, wildcard or scheme source added", () => {
  const manifest = manifestFixture();
  patchRoutesManifest(manifest, { scriptHashes: [sha("s1")], styleHashes: [sha("st1")] });
  const csp = manifest.headers[0].headers[0].value;
  assert.ok(!csp.includes("'unsafe-inline'"));
  assert.ok(!/script-src[^;]*\*/.test(csp));
  assert.ok(!/style-src[^;]*\*/.test(csp));
  assert.ok(!/style-src[^;]*http:/.test(csp));
  assert.ok(!/script-src[^;]*http:/.test(csp));
});

test("does not add unsafe-hashes when there are no style hashes", () => {
  const manifest = manifestFixture();
  patchRoutesManifest(manifest, { scriptHashes: [sha("s1")], styleHashes: [] });
  const style = directive(manifest.headers[0].headers[0].value, "style-src");
  assert.equal(style, "style-src 'self'");
});

test("throws when a framework CSP has no script-src", () => {
  const manifest = {
    headers: [
      {
        source: "/:path*",
        headers: [{ key: "Content-Security-Policy", value: "default-src 'self'" }],
      },
    ],
  };
  assert.throws(
    () => patchRoutesManifest(manifest, { scriptHashes: [sha("s1")], styleHashes: [] }),
    /script-src/,
  );
});

test("inline script hashing ignores external and empty scripts", () => {
  const html =
    '<script src="/chunk.js"></script><script></script><script>let a=1</script>';
  assert.deepEqual(inlineScriptHashes(html), [sha("let a=1")]);
});
