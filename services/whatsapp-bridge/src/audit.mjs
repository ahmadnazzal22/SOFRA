const MAX_EVENTS = 100;

export class SafeAudit {
  #events = [];
  #inboundCount = 0;

  record(type, status = "ok", details = {}) {
    const safe = {
      id: crypto.randomUUID(),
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
    return safe;
  }

  snapshot() {
    return {
      inboundCount: this.#inboundCount,
      events: this.#events.map((event) => structuredClone(event)),
    };
  }
}
