import { appendFileSync, readFileSync, writeFileSync, chmodSync } from "node:fs";
import { randomUUID } from "node:crypto";

const MAX_EVENTS = 100;

export class SafeAudit {
  #events = [];
  #inboundCount = 0;

  constructor(filePath) {
    this.filePath = filePath;
    this.statsPath = filePath.replace(/audit\.jsonl$/, "stats.json");
  }

  load() {
    try {
      const lines = readFileSync(this.filePath, "utf8").split("\n").filter(Boolean);
      this.#events = lines.slice(-MAX_EVENTS).map((line) => JSON.parse(line));
    } catch {
      this.#events = [];
    }
    try {
      const stats = JSON.parse(readFileSync(this.statsPath, "utf8"));
      this.#inboundCount = Number.isSafeInteger(stats.inboundCount) && stats.inboundCount >= 0
        ? stats.inboundCount : 0;
    } catch {
      this.#inboundCount = this.#events.filter((event) => event.type === "message.inbound").length;
    }
  }

  record(type, status = "ok", details = {}) {
    const safe = {
      id: randomUUID(),
      type: String(type).slice(0, 48),
      status: String(status).slice(0, 24),
      at: new Date().toISOString(),
      details: {
        messageType: details.messageType ?? undefined,
        eventId: details.eventId ?? undefined,
        reasonCode: details.reasonCode ?? undefined,
      },
    };
    this.#events.unshift(safe);
    this.#events.length = Math.min(this.#events.length, MAX_EVENTS);
    if (type === "message.inbound") this.#inboundCount += 1;
    try {
      writeFileSync(
        this.filePath,
        this.#events.slice().reverse().map((event) => JSON.stringify(event)).join("\n") + "\n",
        { mode: 0o600 },
      );
      chmodSync(this.filePath, 0o600);
      writeFileSync(this.statsPath, JSON.stringify({ inboundCount: this.#inboundCount }), { mode: 0o600 });
      chmodSync(this.statsPath, 0o600);
    } catch {
      // Audit persistence failures never expose message content or credentials.
    }
    return safe;
  }

  snapshot() {
    return {
      inboundCount: this.#inboundCount,
      events: this.#events.map((event) => structuredClone(event)),
    };
  }
}
