import http from "k6/http";
import { check, sleep } from "k6";

const BASE_URL = __ENV.SOFRA_BASE_URL || "http://127.0.0.1:8002";
const PHONE = __ENV.SOFRA_TEST_PHONE || "";
const PASSWORD = __ENV.SOFRA_TEST_PASSWORD || "";

// Conservative load against the TEST environment only.
// Small concurrency, short duration, no payments, no real messages.
export const options = {
  vus: 5,
  stages: [
    { duration: "10s", target: 5 },
    { duration: "20s", target: 5 },
    { duration: "10s", target: 0 },
  ],
  thresholds: {
    http_req_failed: ["rate<0.05"],
    http_req_duration: ["p(95)<2000"],
  },
};

export default function () {
  if (!PHONE || !PASSWORD) return;

  // Health / readiness (GET, no auth) - baseline latency.
  const health = http.get(`${BASE_URL}/health`);
  check(health, {
    "health status is 200": (r) => r.status === 200,
  });

  // Login endpoint response time (valid test-only account).
  const login = http.post(`${BASE_URL}/auth/login`, JSON.stringify({
    phone: PHONE,
    password: PASSWORD,
  }), { headers: { "Content-Type": "application/json" } });
  const loginOk = login.status === 200;
  check(login, {
    "login status is 200": (r) => r.status === 200,
  });

  // Refresh endpoint performance (session rotation) with this VU's own token.
  if (loginOk) {
    try {
      const refreshToken = login.json("refresh_token");
      const refresh = http.post(`${BASE_URL}/auth/refresh`, JSON.stringify({
        refresh_token: refreshToken,
      }), { headers: { "Content-Type": "application/json" } });
      check(refresh, {
        "refresh status is 200": (r) => r.status === 200,
      });
    } catch { /* refresh token parse failure is not a request failure */ }
  }

  sleep(1);
}
