import { chromium } from "@playwright/test";

const browser = await chromium.launch({ headless: true, args: ["--autoplay-policy=no-user-gesture-required"] });
const page = await browser.newPage();
await page.goto("http://127.0.0.1:3102/signin", { waitUntil: "domcontentloaded", timeout: 30000 });
const result = await page.evaluate(async () => {
  const out = {};
  out.speechSynthesis = "speechSynthesis" in window;
  out.speechRecognition = "SpeechRecognition" in window || "webkitSpeechRecognition" in window;
  out.mediaDevices = !!navigator.mediaDevices;
  try {
    const devices = await navigator.mediaDevices.enumerateDevices();
    out.devices = devices.map((d) => ({ kind: d.kind, label: d.label || "(no label without permission)" }));
  } catch (e) { out.devicesError = String(e); }
  if (out.speechSynthesis) {
    const voices = window.speechSynthesis.getVoices();
    out.voicesCount = voices.length;
    out.voices = voices.slice(0, 10).map((v) => ({ name: v.name, lang: v.lang, default: v.default }));
    // Speak a short utterance and report whether the call itself throws/errors.
    out.speakCall = await new Promise((resolve) => {
      try {
        const u = new SpeechSynthesisUtterance("مرحبا");
        u.lang = "ar-JO";
        u.onend = () => resolve("ended-or-no-voice");
        u.onerror = (ev) => resolve("error:" + (ev.error || "?"));
        window.speechSynthesis.speak(u);
        setTimeout(() => resolve("called-no-immediate-error"), 3000);
      } catch (e) { resolve("threw:" + String(e)); }
    });
    try { window.speechSynthesis.cancel(); } catch {}
  }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    out.getUserMedia = "granted";
    stream.getTracks().forEach((t) => t.stop());
  } catch (e) { out.getUserMedia = "denied-or-unavailable:" + (e && e.name ? e.name : String(e)); }
  return out;
});
console.log(JSON.stringify(result, null, 2));
await browser.close();
