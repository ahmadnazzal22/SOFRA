import assert from "node:assert/strict";
import { test } from "node:test";

import { isCourierPathAllowed } from "../../app/lib/courier-paths.ts";

const UUID = "3f1c2a9e-8b7d-4c6e-9f10-2a3b4c5d6e7f";

test("allows exactly the courier operations the web console performs", () => {
  for (const path of [
    "courier/offers",
    `courier/offers/${UUID}/accept`,
    `courier/offers/${UUID}/reject`,
    "courier/deliveries",
    "courier/wallet",
  ]) {
    assert.equal(isCourierPathAllowed(path), true, path);
  }
});

test("rejects other courier paths", () => {
  for (const path of [
    "courier/settlements",
    "courier/deliveries/history",
    `courier/offers/${UUID}/cancel`,
    "courier/offers/not-a-uuid/accept",
    `courier/offers/${UUID}/accept/extra`,
    "courier/offers/../../admin/users",
    "courier/offers/..%2F..%2Fadmin/users",
    "courier",
  ]) {
    assert.equal(isCourierPathAllowed(path), false, path);
  }
});
