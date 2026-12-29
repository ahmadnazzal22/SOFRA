import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { safeEqual, signBody } from "../src/security.mjs";
import { SafeAudit } from "../src/audit.mjs";
import { createInboundEvent } from "../src/webhook.mjs";

test("HMAC signs timestamp and exact raw body", () => {
  const raw = Buffer.from('{"x":1}');
  const signature = signBody(raw, "12345", "a-long-test-secret-value");
  assert.equal(signature.length, 64);
  assert.notEqual(signature, signBody(Buffer.from('{"x":1} '), "12345", "a-long-test-secret-value"));
  assert.notEqual(signature, signBody(raw, "12346", "a-long-test-secret-value"));
});

test("token comparison rejects different lengths and values", () => {
  assert.equal(safeEqual("secret", "secret"), true);
  assert.equal(safeEqual("secret", "secrets"), false);
  assert.equal(safeEqual("secret", "other"), false);
});

test("inbound events hash sender and event identity", () => {
  const event = createInboundEvent({
    key: { remoteJid: "962790000000@s.whatsapp.net", id: "message-id" },
    message: { conversation: "private message body" },
    messageTimestamp: 123,
  }, "test-sender-reference-secret");
  assert.match(event.event_id, /^wa:[a-f0-9]{64}$/);
  assert.match(event.sender_ref, /^[a-f0-9]{64}$/);
  assert.equal(event.text, "private message body");
  assert.equal(JSON.stringify(event).includes("962790000000"), false);
});

test("safe audit persists only metadata, never message text", () => {
  const dir = mkdtempSync(join(tmpdir(), "sofra-wa-audit-"));
  try {
    const path = join(dir, "audit.jsonl");
    const audit = new SafeAudit(path);
    audit.record("message.inbound", "received", {
      eventId: "wa:abc",
      messageType: "text",
      text: "must never be persisted",
    });
    const restored = new SafeAudit(path);
    restored.load();
    assert.equal(restored.snapshot().inboundCount, 1);
    assert.equal(JSON.stringify(restored.snapshot()).includes("must never be persisted"), false);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});
