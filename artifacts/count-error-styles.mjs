import fs from "node:fs";

for (const file of [".next/server/app/_global-error.html", ".next/server/app/_not-found.html"]) {
  const html = fs.readFileSync(file, "utf8");
  const attrs = [...html.matchAll(/\sstyle="([^"]*)"/gi)].map((m) => m[1]);
  const styleElements = [...html.matchAll(/<style[^>]*>([\s\S]*?)<\/style>/gi)];
  console.log(file, "attrs=" + attrs.length, "styleElements=" + styleElements.length);
  for (const a of attrs) console.log("  attr:", a.slice(0, 60));
}
