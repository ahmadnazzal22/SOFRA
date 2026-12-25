import { test } from "node:test";
import assert from "node:assert";
import { sessionCookieOptions } from "./session-cookies";

function withNodeEnv(env: string | undefined, fn: () => void) {
  const envObj = process.env as Record<string, string | undefined>;
  const orig = envObj.NODE_ENV;
  if (env === undefined) {
    delete envObj.NODE_ENV;
  } else {
    envObj.NODE_ENV = env;
  }
  try {
    fn();
  } finally {
    if (orig === undefined) {
      delete envObj.NODE_ENV;
    } else {
      envObj.NODE_ENV = orig;
    }
  }
}

test("sessionCookieOptions sets secure=false in development", () => {
  withNodeEnv("development", () => {
    const opts = sessionCookieOptions(120);
    assert.strictEqual(opts.secure, false);
    assert.strictEqual(opts.httpOnly, true);
    assert.strictEqual(opts.sameSite, "lax");
    assert.strictEqual(opts.path, "/");
    assert.strictEqual(opts.maxAge, 120);
  });
});

test("sessionCookieOptions sets secure=true in production", () => {
  withNodeEnv("production", () => {
    const opts = sessionCookieOptions(120);
    assert.strictEqual(opts.secure, true);
    assert.strictEqual(opts.httpOnly, true);
    assert.strictEqual(opts.sameSite, "lax");
    assert.strictEqual(opts.path, "/");
    assert.strictEqual(opts.maxAge, 120);
  });
});

test("sessionCookieOptions sets secure=false when NODE_ENV is unset", () => {
  withNodeEnv(undefined, () => {
    const opts = sessionCookieOptions(120);
    assert.strictEqual(opts.secure, false);
  });
});

test("sessionCookieOptions uses correct maxAge for access and refresh cookies", () => {
  withNodeEnv("production", () => {
    const accessOpts = sessionCookieOptions(120);
    const refreshOpts = sessionCookieOptions(60 * 60 * 24 * 30);
    assert.strictEqual(accessOpts.maxAge, 120);
    assert.strictEqual(refreshOpts.maxAge, 60 * 60 * 24 * 30);
    assert.strictEqual(accessOpts.secure, true);
    assert.strictEqual(refreshOpts.secure, true);
  });
});
