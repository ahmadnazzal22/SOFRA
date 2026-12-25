import assert from "node:assert/strict";
import { test } from "node:test";

import { safeConsoleQuery } from "../../app/lib/console-query.ts";

const START = "2026-01-01T00:00:00.000Z";
const END = "2026-01-02T00:00:00.000Z";

function forwarded(search, root = "finance") {
  const out = safeConsoleQuery(search, root);
  return out === null ? null : [...new URLSearchParams(out)];
}

test("start/end pass through unchanged", () => {
  assert.deepEqual(forwarded(`?start=${START}&end=${END}`), [
    ["start", START],
    ["end", END],
  ]);
});

test("from/to are normalized to the backend's start/end", () => {
  assert.deepEqual(forwarded(`?from=${START}&to=${END}`), [
    ["start", START],
    ["end", END],
  ]);
});

test("matching aliases collapse to one canonical value", () => {
  assert.deepEqual(
    forwarded(`?start=${START}&from=${START}&end=${END}&to=${END}`),
    [
      ["start", START],
      ["end", END],
    ],
  );
});

test("conflicting aliases are rejected", () => {
  assert.equal(forwarded(`?start=${START}&from=${END}`), null);
  assert.equal(forwarded(`?end=${END}&to=${START}`), null);
});

test("unknown query keys are rejected", () => {
  assert.equal(forwarded("?bypass_limits=1"), null);
});

test("invalid date formats are rejected", () => {
  assert.equal(forwarded("?start=2026-01-01"), null);
  assert.equal(forwarded("?start=not-a-date"), null);
  // A naive timestamp has no explicit timezone and is rejected.
  assert.equal(forwarded("?start=2026-01-01T00:00:00"), null);
});

test("start later than end is rejected", () => {
  assert.equal(forwarded(`?start=${END}&end=${START}`), null);
});

test("missing optional bounds are allowed", () => {
  assert.deepEqual(forwarded("?limit=10"), [["limit", "10"]]);
  assert.deepEqual(forwarded(`?start=${START}`), [["start", START]]);
});

test("pagination and other supported filters are preserved", () => {
  assert.deepEqual(
    forwarded(`?status=paid&limit=10&offset=5&start=${START}&end=${END}`),
    [
      ["status", "paid"],
      ["limit", "10"],
      ["offset", "5"],
      ["start", START],
      ["end", END],
    ],
  );
});

test("non-finance surfaces keep their own from/to meaning", () => {
  assert.equal(safeConsoleQuery("?from=x&to=y", "admin"), "?from=x&to=y");
});
