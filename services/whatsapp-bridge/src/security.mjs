import { createHmac, timingSafeEqual } from "node:crypto";

export function safeEqual(left, right) {
  const a = Buffer.from(String(left ?? ""));
  const b = Buffer.from(String(right ?? ""));
  return a.length === b.length && timingSafeEqual(a, b);
}

export function signBody(rawBody, timestamp, secret) {
  return createHmac("sha256", secret)
    .update(String(timestamp))
    .update(".")
    .update(rawBody)
    .digest("hex");
}

export function verifyLocalToken(request, expectedToken) {
  const authorization = request.headers.authorization ?? "";
  const supplied = authorization.startsWith("Bearer ")
    ? authorization.slice(7)
    : "";
  return Boolean(expectedToken) && safeEqual(supplied, expectedToken);
}
