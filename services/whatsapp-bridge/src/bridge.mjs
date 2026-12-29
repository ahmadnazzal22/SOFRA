import { mkdir, chmod, readFile, writeFile, rename, stat, rm } from "node:fs/promises";
import { join } from "node:path";
import makeWASocket, { DisconnectReason, useSqliteAuthState } from "@whiskeysockets/baileys";
import pino from "pino";
import qrcode from "qrcode";
import qrcodeTerminal from "qrcode-terminal";
import { SafeAudit } from "./audit.mjs";
import { createInboundEvent, deliverWebhook } from "./webhook.mjs";

const logger = pino({ level: "silent" });

async function ensurePrivateDirectory(path) {
  await mkdir(path, { recursive: true, mode: 0o700 });
  await chmod(path, 0o700);
}

export class WhatsAppBridge {
  constructor(config) {
    this.config = config;
    this.audit = new SafeAudit(join(config.dataDir, "audit.jsonl"));
    this.socket = null;
    this.status = "offline";
    this.qrDataUrl = null;
    this.connectedAt = null;
    this.lastConnectionAt = null;
    this.lastDisconnectCode = null;
    this.receiveEnabled = config.receiveEnabled && Boolean(config.webhookUrl && config.webhookSecret);
    this.sendEnabled = false;
    this.settingsPath = join(config.dataDir, "settings.json");
    this.authPath = join(config.dataDir, "session.sqlite");
  }

  async init() {
    await ensurePrivateDirectory(this.config.dataDir);
    this.audit.load();
    try {
      const raw = await readFile(this.settingsPath, "utf8");
      const saved = JSON.parse(raw);
      this.receiveEnabled = saved.receiveEnabled === true && Boolean(this.config.webhookUrl && this.config.webhookSecret);
      this.lastConnectionAt = typeof saved.lastConnectionAt === "string" ? saved.lastConnectionAt : null;
      // Sending is always fail-closed on process restart.
      this.sendEnabled = false;
    } catch {
      await this.#saveSettings();
    }
  }

  async #saveSettings() {
    const temporary = `${this.settingsPath}.tmp`;
    await writeFile(temporary, JSON.stringify({
      receiveEnabled: this.receiveEnabled,
      lastConnectionAt: this.lastConnectionAt,
      sendEnabled: false,
      updatedAt: new Date().toISOString(),
    }), { mode: 0o600 });
    await rename(temporary, this.settingsPath);
    await chmod(this.settingsPath, 0o600);
  }

  async connect() {
    if (this.socket && ["connecting", "connected", "qr", "reconnecting"].includes(this.status)) {
      return this.snapshot();
    }
    this.status = "connecting";
    this.audit.record("connection.start");
    const { state, saveCreds } = await useSqliteAuthState({ dbPath: this.authPath });
    await chmod(this.authPath, 0o600).catch(() => {});
    const socket = makeWASocket({
      auth: state,
      autoConnect: false,
      logger,
      markOnlineOnConnect: false,
      syncFullHistory: false,
    });
    this.socket = socket;
    socket.ev.on("creds.update", saveCreds);
    socket.ev.on("connection.update", async (update) => {
      if (update.qr) {
        this.status = "qr";
        this.qrDataUrl = await qrcode.toDataURL(update.qr, { errorCorrectionLevel: "M", margin: 2 });
        if (this.config.printQrToTerminal && process.stdout.isTTY) {
          qrcodeTerminal.generate(update.qr, { small: true });
        }
        this.audit.record("connection.qr_ready");
      }
      if (update.connection === "open") {
        this.status = "connected";
        this.connectedAt = new Date().toISOString();
        this.lastConnectionAt = this.connectedAt;
        await this.#saveSettings();
        this.qrDataUrl = null;
        this.lastDisconnectCode = null;
        this.audit.record("connection.open");
      }
      if (update.connection === "close") {
        const code = update.lastDisconnect?.error?.output?.statusCode ?? null;
        const reconnecting = socket.getStatus?.() === "reconnecting";
        this.lastDisconnectCode = code;
        this.status = code === DisconnectReason.loggedOut ? "logged_out" : reconnecting ? "reconnecting" : "offline";
        this.qrDataUrl = null;
        this.audit.record("connection.close", "warning", { reasonCode: code });
        if (code === DisconnectReason.loggedOut || !reconnecting) this.socket = null;
        // With autoConnect:false Baileys manages transient reconnects on this socket.
      }
    });
    socket.ev.on("messages.upsert", async ({ messages, type }) => {
      if (type !== "notify" || !this.receiveEnabled) return;
      for (const message of messages) {
        if (!message.message || message.key?.fromMe) continue;
        const event = createInboundEvent(message, this.config.webhookSecret);
        this.audit.record("message.inbound", "received", {
          eventId: event.event_id,
          messageType: event.message_type,
        });
        try {
          const result = await deliverWebhook(event, {
            url: this.config.webhookUrl,
            secret: this.config.webhookSecret,
            timeoutMs: this.config.webhookTimeoutMs,
          });
          this.audit.record("webhook.delivered", "ok", {
            eventId: event.event_id,
            messageType: event.message_type,
          });
        } catch {
          this.audit.record("webhook.delivery_failed", "error", {
            eventId: event.event_id,
            messageType: event.message_type,
          });
        }
      }
    });
    socket.connect().catch(() => {
      if (this.socket === socket) this.socket = null;
      this.status = "offline";
      this.audit.record("connection.failed", "error");
    });
    return this.snapshot();
  }

  async disconnect() {
    if (this.socket) {
      const socket = this.socket;
      await socket.disconnect();
      await socket.destroy();
      if (this.socket === socket) this.socket = null;
    }
    this.status = "offline";
    this.qrDataUrl = null;
    this.audit.record("connection.disconnected");
    return this.snapshot();
  }

  async logout(confirm) {
    if (confirm !== true) throw new Error("Explicit confirmation is required");
    if (this.socket) {
      const socket = this.socket;
      await socket.logout();
      await socket.destroy();
      if (this.socket === socket) this.socket = null;
    }
    this.status = "logged_out";
    this.qrDataUrl = null;
    await Promise.all([
      rm(this.authPath, { force: true }),
      rm(`${this.authPath}-wal`, { force: true }),
      rm(`${this.authPath}-shm`, { force: true }),
    ]);
    this.audit.record("session.logged_out");
    return this.snapshot();
  }

  async setSettings(body) {
    if (typeof body.receiveEnabled === "boolean") {
      if (body.receiveEnabled && !(this.config.webhookUrl && this.config.webhookSecret)) {
        throw new Error("Webhook receiver is not configured");
      }
      this.receiveEnabled = body.receiveEnabled;
    }
    // This bridge deliberately has no send endpoint. The switch is an explicit
    // policy flag only; it never enables outbound sends in this release.
    if (typeof body.sendEnabled === "boolean") {
      this.sendEnabled = false;
    }
    await this.#saveSettings();
    this.audit.record("settings.updated");
    return this.snapshot();
  }

  async getQr() {
    return this.qrDataUrl;
  }

  async snapshot() {
    let sessionExists = false;
    try { await stat(this.authPath); sessionExists = true; } catch {}
    const events = this.audit.snapshot();
    return {
      status: this.status,
      session: sessionExists ? (this.status === "logged_out" ? "logged_out" : "present") : "not_paired",
      connectedAt: this.connectedAt,
      lastConnectionAt: this.lastConnectionAt,
      lastDisconnectCode: this.lastDisconnectCode,
      inboundCount: events.inboundCount,
      receiveEnabled: this.receiveEnabled,
      sendEnabled: false,
      webhookConfigured: Boolean(this.config.webhookUrl && this.config.webhookSecret),
      recentEvents: events.events,
    };
  }
}
