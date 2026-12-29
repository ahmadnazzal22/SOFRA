import { createHash, createHmac, randomUUID } from "node:crypto";
import { signBody } from "./security.mjs";

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

export async function deliverWebhook(event, { url, secret, timeoutMs = 5000 }) {
  if (!url || !secret) throw new Error("Webhook receiver is not configured");
  const rawBody = Buffer.from(JSON.stringify(event), "utf8");
  const timestamp = String(Math.floor(Date.now() / 1000));
  const signature = signBody(rawBody, timestamp, secret);
  let lastError;

  for (let attempt = 0; attempt < 4; attempt += 1) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), timeoutMs);
    try {
      const response = await fetch(url, {
        method: "POST",
        headers: {
          "content-type": "application/json",
          "x-sofra-timestamp": timestamp,
          "x-sofra-signature": `sha256=${signature}`,
          "x-sofra-event-id": event.event_id,
        },
        body: rawBody,
        signal: controller.signal,
      });
      if (response.ok) return { delivered: true, status: response.status };
      lastError = new Error(`Webhook returned HTTP ${response.status}`);
    } catch (error) {
      lastError = error;
    } finally {
      clearTimeout(timeout);
    }
    if (attempt < 3) await sleep(250 * (2 ** attempt));
  }
  throw lastError ?? new Error("Webhook delivery failed");
}

export function createInboundEvent(message, senderSecret) {
  const remoteJid = message.key?.remoteJid ?? "";
  const messageId = message.key?.id ?? randomUUID();
  const type = message.message?.conversation ? "text"
    : message.message?.extendedTextMessage ? "text"
    : message.message?.imageMessage ? "image"
    : message.message?.audioMessage ? "audio"
    : message.message?.videoMessage ? "video"
    : message.message?.documentMessage ? "document"
    : "other";
  const text = message.message?.conversation
    ?? message.message?.extendedTextMessage?.text
    ?? null;

  return {
    schema_version: 1,
    event_id: `wa:${createHash("sha256").update(remoteJid + ":" + messageId).digest("hex")}`,
    sender_ref: createHmac("sha256", senderSecret).update("sender-ref:").update(remoteJid).digest("hex"),
    message_type: type,
    text,
    timestamp: Number(message.messageTimestamp ?? Math.floor(Date.now() / 1000)),
    is_group: remoteJid.endsWith("@g.us"),
  };
}
