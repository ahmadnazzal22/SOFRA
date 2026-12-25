import assert from "node:assert/strict";
import { test } from "node:test";

import {
  acquireScrollLock,
  FIXED_SCROLL_LOCK_CLASS,
  SCROLL_LOCK_CLASS,
} from "../../app/lib/scroll-lock.ts";

function fakeElement(initial = []) {
  const tokens = new Set(initial);
  return {
    classList: {
      contains: (token) => tokens.has(token),
      add: (token) => tokens.add(token),
      remove: (token) => tokens.delete(token),
    },
    tokens,
  };
}

test("locks on acquire and restores on release", () => {
  const element = fakeElement();
  const release = acquireScrollLock(element);
  assert.ok(element.tokens.has(SCROLL_LOCK_CLASS));
  release();
  assert.ok(!element.tokens.has(SCROLL_LOCK_CLASS));
});

test("preserves a lock that existed before acquiring", () => {
  const element = fakeElement([SCROLL_LOCK_CLASS]);
  const release = acquireScrollLock(element);
  release();
  assert.ok(element.tokens.has(SCROLL_LOCK_CLASS), "pre-existing lock must survive");
});

test("reference counts nested overlays and releases out of order", () => {
  const element = fakeElement();
  const outer = acquireScrollLock(element);
  const inner = acquireScrollLock(element);
  inner();
  assert.ok(element.tokens.has(SCROLL_LOCK_CLASS), "outer lock still held");
  outer();
  assert.ok(!element.tokens.has(SCROLL_LOCK_CLASS));
});

test("release is idempotent", () => {
  const element = fakeElement();
  const release = acquireScrollLock(element);
  release();
  release();
  assert.ok(!element.tokens.has(SCROLL_LOCK_CLASS));
});

test("supports a distinct class for the fixed drawer lock", () => {
  const element = fakeElement();
  const release = acquireScrollLock(element, FIXED_SCROLL_LOCK_CLASS);
  assert.ok(element.tokens.has(FIXED_SCROLL_LOCK_CLASS));
  assert.ok(!element.tokens.has(SCROLL_LOCK_CLASS));
  release();
  assert.ok(!element.tokens.has(FIXED_SCROLL_LOCK_CLASS));
});

test("different lock classes are reference counted independently", () => {
  const element = fakeElement();
  const modal = acquireScrollLock(element);
  const drawer = acquireScrollLock(element, FIXED_SCROLL_LOCK_CLASS);
  modal();
  assert.ok(element.tokens.has(FIXED_SCROLL_LOCK_CLASS), "drawer lock still held");
  drawer();
  assert.ok(!element.tokens.has(FIXED_SCROLL_LOCK_CLASS));
});
