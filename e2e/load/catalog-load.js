// SOFRA catalog load test (k6 0.55.x)
//
// Read-only public endpoints only: no authentication, no writes, no payments.
// Run against an isolated local stack:
//   k6 run --summary-export ../docs/evidence/k6-summary.json e2e/load/catalog-load.js
//
// Environment:
//   BASE_URL  default http://127.0.0.1:8000
import http from "k6/http";
import { check } from "k6";
import { Rate } from "k6/metrics";

const BASE_URL = __ENV.BASE_URL || "http://127.0.0.1:8000";
const failed = new Rate("failed_checks");

export const options = {
  scenarios: {
    catalog_read: {
      executor: "ramping-vus",
      startVUs: 1,
      stages: [
        { duration: "10s", target: 5 },
        { duration: "20s", target: 10 },
        { duration: "5s", target: 0 },
      ],
      gracefulRampDown: "5s",
    },
  },
  thresholds: {
    // Generous ceilings for a single laptop container; a regression that
    // breaks the read path shows up as a threshold breach, not a vague feeling.
    http_req_failed: ["rate<0.01"],
    "http_req_duration{endpoint:search}": ["p(95)<1500"],
    "http_req_duration{endpoint:branches}": ["p(95)<1000"],
    "http_req_duration{endpoint:health}": ["p(95)<500"],
  },
};

const queries = ["مشبعة", "قهوة", "برجر", "دجاج", "حلويات"];

export default function catalogLoadIteration() {
  const health = http.get(`${BASE_URL}/health`, { tags: { endpoint: "health" } });
  failed.add(!check(health, { "health 200": (r) => r.status === 200 }));

  const branches = http.get(`${BASE_URL}/branches`, { tags: { endpoint: "branches" } });
  failed.add(
    !check(branches, {
      "branches 200": (r) => r.status === 200,
      "branches is a JSON array": (r) => Array.isArray(r.json()),
    }),
  );

  const query = queries[Math.floor(Math.random() * queries.length)];
  const search = http.get(
    `${BASE_URL}/catalog/search?q=${encodeURIComponent(query)}`,
    { tags: { endpoint: "search" } },
  );
  failed.add(
    !check(search, {
      "search 200": (r) => r.status === 200,
      "search returns results": (r) => {
        const body = r.json();
        return Array.isArray(body) ? body.length > 0 : Array.isArray(body.results);
      },
    }),
  );
}
