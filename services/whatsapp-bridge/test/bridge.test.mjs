import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createServer } from "node:http";
import { safeEqual, signBody } from "../src/security.mjs";
import { SafeAudit } from "../src/audit.mjs";
import { createInboundEvent, deliverWebhook } from "../src/webhook.mjs";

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

test("webhook transport sends raw JSON and timestamped HMAC to a loopback receiver", async (t) => {
  const secret = "test-webhook-secret-that-is-long-enough-for-hmac";
  let received = null;
  const server = createServer(async (request, response) => {
    const chunks = [];
    for await (const chunk of request) chunks.push(chunk);
    received = {
      headers: request.headers,
      raw: Buffer.concat(chunks),
    };
    response.writeHead(202);
    response.end();
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  t.after(() => new Promise((resolve) => server.close(resolve)));

  const address = server.address();
  const event = {
    schema_version: 1,
    event_id: "wa:" + "a".repeat(64),
    sender_ref: "b".repeat(64),
    message_type: "text",
    text: "loopback test only",
    timestamp: 123,
    is_group: false,
  };
  const result = await deliverWebhook(event, {
    url: `http://127.0.0.1:${address.port}/integrations/whatsapp/webhook`,
    secret,
  });

  assert.equal(result.delivered, true);
  assert.equal(result.status, 202);
  assert.deepEqual(JSON.parse(received.raw.toString("utf8")), event);
  const timestamp = received.headers["x-sofra-timestamp"];
  const signature = received.headers["x-sofra-signature"];
  assert.equal(signature, "sha256=" + signBody(received.raw, timestamp, secret));
  assert.equal(received.headers["x-sofra-event-id"], event.event_id);
});
