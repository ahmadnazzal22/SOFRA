// Prints the first URL that answers, so the browser and the demo open the
// same preview. Usage: node scripts/find-preview-server.mjs <url>
import { setTimeout } from "node:timers/promises";

const url = process.argv[2];
if (!url) {
  console.error("usage: node scripts/find-preview-server.mjs <url>");
  process.exit(2);
}

for (let attempt = 1; attempt <= 60; attempt += 1) {
  try {
    const controller = new AbortController();
    const timer = setTimeout(4000, controller, { signal: controller.signal });
    const response = await fetch(url, {
      signal: controller.signal,
      method: "HEAD",
    });
    timer.clear();
    if (response.ok || response.status < 500) {
      console.log(response.url);
      process.exit(0);
    }
  } catch {
    // Not ready yet.
  }
  await setTimeout(500);
}

console.error(`Timed out waiting for ${url}`);
process.exit(1);
