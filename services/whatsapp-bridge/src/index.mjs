import { resolve } from "node:path";
import { WhatsAppBridge } from "./bridge.mjs";
import { startHttpServer } from "./server.mjs";

function required(name) {
  const value = process.env[name]?.trim();
  if (!value) throw new Error(`Missing required setting: ${name}`);
  return value;
}

process.umask(0o077);

const config = {
  host: process.env.BRIDGE_BIND_HOST?.trim() || "127.0.0.1",
  port: Number(process.env.BRIDGE_PORT || 8091),
  localToken: required("BRIDGE_LOCAL_TOKEN"),
  dataDir: resolve(process.env.BRIDGE_DATA_DIR || "./var"),
  webhookUrl: process.env.SOFRA_WEBHOOK_URL?.trim() || "",
  webhookSecret: process.env.SOFRA_WHATSAPP_WEBHOOK_HMAC_SECRET?.trim() || "",
  webhookTimeoutMs: Number(process.env.SOFRA_WEBHOOK_TIMEOUT_MS || 5000),
  receiveEnabled: process.env.WHATSAPP_RECEIVE_ENABLED === "true",
  printQrToTerminal: process.env.BRIDGE_PRINT_QR_TO_TERMINAL === "true",
};

if (Buffer.byteLength(config.localToken) < 32) {
  throw new Error("BRIDGE_LOCAL_TOKEN must contain at least 32 bytes");
}
if (config.webhookSecret && Buffer.byteLength(config.webhookSecret) < 32) {
  throw new Error("SOFRA_WHATSAPP_WEBHOOK_HMAC_SECRET must contain at least 32 bytes");
}
if (!Number.isInteger(config.port) || config.port < 1024 || config.port > 65535) {
  throw new Error("BRIDGE_PORT is invalid");
}

const bridge = new WhatsAppBridge(config);
await bridge.init();
const server = startHttpServer(bridge, config);
console.info("SOFRA WhatsApp Bridge HTTP service started", {
  host: config.host,
  port: config.port,
  webhookConfigured: Boolean(config.webhookUrl && config.webhookSecret),
});

let shuttingDown = false;
async function shutdown() {
  if (shuttingDown) return;
  shuttingDown = true;
  await bridge.disconnect().catch(() => {});
  server.close(() => process.exit(0));
  setTimeout(() => process.exit(1), 5000).unref();
}
process.on("SIGINT", shutdown);
process.on("SIGTERM", shutdown);
