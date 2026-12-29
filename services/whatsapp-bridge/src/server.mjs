import { createServer } from "node:http";
import { verifyLocalToken } from "./security.mjs";

const MAX_BODY = 16 * 1024;

async function readJson(request) {
  const chunks = [];
  let size = 0;
  for await (const chunk of request) {
    size += chunk.length;
    if (size > MAX_BODY) throw new Error("Request body too large");
    chunks.push(chunk);
  }
  if (!size) return {};
  return JSON.parse(Buffer.concat(chunks).toString("utf8"));
}

function send(response, status, value) {
  response.writeHead(status, {
    "content-type": "application/json; charset=utf-8",
    "cache-control": "no-store",
    "x-content-type-options": "nosniff",
  });
  response.end(JSON.stringify(value));
}

export function startHttpServer(bridge, config) {
  const server = createServer(async (request, response) => {
    const url = new URL(request.url ?? "/", "http://127.0.0.1");
    if (request.method === "GET" && url.pathname === "/health") {
      return send(response, 200, { status: "ok" });
    }
    if (!verifyLocalToken(request, config.localToken)) {
      return send(response, 401, { error: "unauthorized" });
    }
    try {
      if (request.method === "GET" && url.pathname === "/v1/status") {
        return send(response, 200, await bridge.snapshot());
      }
      if (request.method === "GET" && url.pathname === "/v1/qr") {
        return send(response, 200, { qrDataUrl: await bridge.getQr() });
      }
      if (request.method === "POST" && url.pathname === "/v1/connect") {
        return send(response, 200, await bridge.connect());
      }
      if (request.method === "POST" && url.pathname === "/v1/disconnect") {
        return send(response, 200, await bridge.disconnect());
      }
      if (request.method === "POST" && url.pathname === "/v1/logout") {
        const body = await readJson(request);
        return send(response, 200, await bridge.logout(body.confirm));
      }
      if (request.method === "POST" && url.pathname === "/v1/settings") {
        return send(response, 200, await bridge.setSettings(await readJson(request)));
      }
      if (request.method === "GET" && url.pathname === "/v1/events") {
        return send(response, 200, bridge.audit.snapshot());
      }
      return send(response, 404, { error: "not_found" });
    } catch (error) {
      const status = error.message === "Explicit confirmation is required" ? 400
        : error.message === "Webhook receiver is not configured" ? 503 : 500;
      const code = status === 400 ? "confirmation_required"
        : status === 503 ? "webhook_not_configured" : "bridge_error";
      return send(response, status, { error: code });
    }
  });
  server.listen(config.port, config.host);
  return server;
}
