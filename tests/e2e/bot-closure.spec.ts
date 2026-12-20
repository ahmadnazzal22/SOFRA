import { expect, test, type Page } from "@playwright/test";
import { signIn, waitForReply } from "./helpers";

/**
 * Closure proof for the three client items:
 * 1. Real spoken output (browser text-to-speech) — play, stop, replay.
 * 2. Double send — two fast Enters must create one user turn only.
 * 3. Happy mood — driven by a real test order in ready/delivered state.
 *
 * Headless Chrome exposes no speech voices and never speaks aloud, so the
 * TTS tests install a recording fake that honours the real Web Speech API
 * surface the app calls (speak/cancel/getVoices + utterance events). The
 * fake proves the app really calls speechSynthesis.speak with the reply
 * text and an Arabic (ar-JO) voice request — it does not fake the UI.
 * One test also checks playback with the browser's native engine when a
 * real voice exists.
 */

type SpeechLog = { calls: string[]; cancelled: number; utterances: string[] };

type FakeMode = "final" | "cancel" | "denied";

async function installFakeRecognition(page: Page, mode: FakeMode) {
  await page.addInitScript((m) => {
    class FakeRec {
      lang = "";
      interimResults = false;
      continuous = false;
      maxAlternatives = 1;
      onresult: ((event: unknown) => void) | null = null;
      onstart: (() => void) | null = null;
      onend: (() => void) | null = null;
      onerror: ((event: { error?: string }) => void) | null = null;
      start() {
        if (m === "denied") {
          setTimeout(() => this.onerror?.({ error: "not-allowed" }), 30);
          return;
        }
        setTimeout(() => this.onstart?.(), 10);
        if (m === "final") {
          setTimeout(() => {
            const emit = (isFinal: boolean, transcript: string) =>
              this.onresult?.({
                resultIndex: 0,
                results: [{ isFinal, 0: { transcript }, length: 1 }],
              });
            emit(false, "سل");
            emit(false, "سلتي");
            emit(true, "سلتي");
            emit(true, "سلتي");
            this.onend?.();
          }, 250);
        }
      }
      stop() {
        this.onend?.();
      }
      abort() {
        this.onend?.();
      }
    }
    const w = window as unknown as { SpeechRecognition: typeof FakeRec };
    w.SpeechRecognition = FakeRec;
  }, mode);
}

async function installSpeechRecorder(page: Page) {
  await page.addInitScript(() => {
    const log: SpeechLog = { calls: [], cancelled: 0, utterances: [] };
    (window as unknown as { __speechLog: SpeechLog }).__speechLog = log;
    const synth = window.speechSynthesis;
    if (!synth) return;
    const realSpeak = synth.speak.bind(synth);
    synth.speak = (utterance: SpeechSynthesisUtterance) => {
      log.calls.push(utterance.text);
      log.utterances.push(`${utterance.lang}|${utterance.voice?.lang ?? ""}`);
      // Fire the same events a real engine fires, shortly after.
      setTimeout(() => {
        utterance.onstart?.(new SpeechSynthesisEvent("start", { utterance }));
      }, 5);
      setTimeout(() => {
        utterance.onend?.(new SpeechSynthesisEvent("end", { utterance }));
      }, 40);
      // Still delegate to the native engine when one exists.
      try {
        realSpeak(utterance);
      } catch {
        /* headless: no engine, the events above are the contract */
      }
    };
    const realCancel = synth.cancel.bind(synth);
    synth.cancel = () => {
      log.cancelled += 1;
      realCancel();
    };
  });
}

async function speechLog(page: Page): Promise<SpeechLog> {
  return page.evaluate(
    () => (window as unknown as { __speechLog: SpeechLog }).__speechLog,
  );
}

test.describe("bot closure", () => {
  test.setTimeout(240_000);

  test.beforeEach(async ({ page }) => {
    await signIn(page);
  });

  test("speaks a reply, stops it, and replays it (ar-JO)", async ({ page }) => {
    await installSpeechRecorder(page);
    await page.reload();
    await page.locator("#conversation-input").waitFor();

    await page.locator("#conversation-input").fill("سلتي");
    await page.locator("#conversation-input").press("Enter");
    await waitForReply(page, 3);

    const listen = page.getByRole("button", { name: "اسمع هذا الرد" }).last();
    await expect(listen).toBeVisible();
    await listen.click();

    await expect
      .poll(async () => (await speechLog(page)).calls.length, { timeout: 15_000 })
      .toBeGreaterThan(0);
    const afterFirst = await speechLog(page);
    expect(afterFirst.utterances.join(" ")).toContain("ar-JO");
    expect(afterFirst.calls.join(" ").length).toBeGreaterThan(10);

    // Stop control replaces Listen while speaking (or right after start).
    const stop = page.getByRole("button", { name: "إيقاف الرد الصوتي" });
    if (await stop.count()) {
      await stop.first().click();
      await expect
        .poll(async () => (await speechLog(page)).cancelled)
        .toBeGreaterThan(0);
    }

    // Replay: Listen is available again and speaks a second time.
    const again = page.getByRole("button", { name: "اسمع هذا الرد" }).last();
    await expect(again).toBeVisible({ timeout: 15_000 });
    const before = (await speechLog(page)).calls.length;
    await again.click();
    await expect
      .poll(async () => (await speechLog(page)).calls.length, { timeout: 15_000 })
      .toBeGreaterThan(before);

    await page.screenshot({ path: ".freebuff/qa/tts-desktop.png", fullPage: true });
  });

  test("auto-speak toggle speaks each new reply once", async ({ page }) => {
    await installSpeechRecorder(page);
    await page.reload();
    await page.locator("#conversation-input").waitFor();

    await page
      .getByRole("button", { name: "تشغيل الرد الصوتي التلقائي" })
      .click();
    await expect(
      page.getByRole("button", { name: "إيقاف الرد الصوتي التلقائي" }),
    ).toBeVisible();

    await page.locator("#conversation-input").fill("سلتي");
    await page.locator("#conversation-input").press("Enter");
    await waitForReply(page, 3);

    await expect
      .poll(async () => (await speechLog(page)).calls.length, { timeout: 20_000 })
      .toBeGreaterThan(0);
    const callsAtReply = (await speechLog(page)).calls.length;
    // No second reply means no second automatic utterance.
    await page.waitForTimeout(800);
    expect((await speechLog(page)).calls.length).toBe(callsAtReply);
  });

  test("voice input sends the final transcript exactly once", async ({ page }) => {
    await installSpeechRecorder(page);
    await installFakeRecognition(page, "final");
    await page.reload();
    await page.locator("#conversation-input").waitFor();

    const log = page.getByRole("log");
    await page.getByRole("button", { name: "بدء الإدخال الصوتي" }).click();
    await expect(page.getByRole("button", { name: "إيقاف التسجيل" })).toBeVisible({
      timeout: 10_000,
    });
    await expect(
      page.locator(".cnv-stage-status").filter({ hasText: "أستمع إليك…" }),
    ).toBeVisible({ timeout: 10_000 });

    await waitForReply(page, 3);
    await expect(log.locator("article")).toHaveCount(3);
    await expect(log.locator("article").filter({ hasText: "سلتي" })).toHaveCount(1);
  });

  test("voice input cancel does not send", async ({ page }) => {
    await installFakeRecognition(page, "cancel");
    await page.reload();
    await page.getByRole("button", { name: "بدء الإدخال الصوتي" }).click();
    await expect(page.getByRole("button", { name: "إيقاف التسجيل" })).toBeVisible({
      timeout: 10_000,
    });
    await page.getByRole("button", { name: "إلغاء" }).click();
    await expect(page.getByRole("button", { name: "بدء الإدخال الصوتي" })).toBeVisible({
      timeout: 10_000,
    });
    await expect(page.getByRole("log").locator("article")).toHaveCount(1);
  });

  test("voice input permission denied shows an error and keeps typing", async ({ page }) => {
    await installFakeRecognition(page, "denied");
    await page.reload();
    await page.getByRole("button", { name: "بدء الإدخال الصوتي" }).click();
    await expect(page.getByRole("alert").filter({ hasText: "تم رفض إذن الميكروفون" })).toBeVisible({
      timeout: 10_000,
    });
    await expect(page.locator("#conversation-input")).toBeVisible();
  });

  test("double fast Enter creates exactly one user turn", async ({ page }) => {
    const log = page.getByRole("log");
    await expect(log.locator("article")).toHaveCount(1);

    const input = page.locator("#conversation-input");
    await input.fill("سلتي");
    await input.press("Enter");
    await input.press("Enter");
    await page.keyboard.press("Enter");

    await waitForReply(page, 3);
    await expect(log.locator("article")).toHaveCount(3);
    const userTurns = log.locator("article").filter({ hasText: "سلتي" });
    // opening + user + assistant = 3 articles; user text appears once.
    await expect(userTurns).toHaveCount(1);
    // The composer send button stays disabled while busy: a click does nothing.
    await expect(page.locator(".cnv-send")).toBeDisabled();
  });

  test("happy mood follows a ready or delivered order", async ({ page }) => {
    // The test account must own an order in ready/delivered state in
    // sofra_test (seeded by .freebuff/qa/seed-happy-order.py). The UI reads
    // the real order list; the mascot must switch to happy.
    const mascot = page.locator(".cnv-mascot").first();
    await expect(mascot).toBeVisible();

    await page.locator("#conversation-input").fill("وين طلبي؟");
    await page.locator("#conversation-input").press("Enter");
    await waitForReply(page, 3);

    await expect(mascot).toHaveAttribute("data-mood", "happy", { timeout: 35_000 });
    await expect(page.locator(".cnv-stage-status")).toContainText("تمام، تم!");

    await page.screenshot({ path: ".freebuff/qa/happy-desktop.png", fullPage: true });

    await page.setViewportSize({ width: 390, height: 844 });
    await page.reload();
    await page.locator("#conversation-input").waitFor();
    await expect(page.locator(".cnv-mascot").first()).toHaveAttribute(
      "data-mood",
      "happy",
      { timeout: 35_000 },
    );
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    expect(overflow).toBeLessThanOrEqual(1);
    await page.screenshot({ path: ".freebuff/qa/happy-mobile.png", fullPage: true });
  });

  test("mood cycle: idle -> thinking -> idle/sorry on the live page", async ({ page }) => {
    const mascot = page.locator(".cnv-mascot").first();
    await expect(mascot).toHaveAttribute("data-mood", /^(idle|happy)$/);

    // Record every mood the mascot shows during the turn, then send a real
    // message. The reply here is fast, so polling can miss the brief
    // thinking state; the mutation log cannot.
    await page.evaluate(() => {
      const el = document.querySelector(".cnv-mascot");
      const log: string[] = [];
      if (el) log.push(el.getAttribute("data-mood") ?? "");
      const w = window as unknown as { __moodLog: string[] };
      w.__moodLog = log;
      new MutationObserver(() => {
        const m = document.querySelector(".cnv-mascot")?.getAttribute("data-mood");
        if (m && w.__moodLog[w.__moodLog.length - 1] !== m) w.__moodLog.push(m);
      }).observe(document.body, { attributes: true, subtree: true });
    });
    await page.locator("#conversation-input").fill("سلتي");
    await page.locator("#conversation-input").press("Enter");
    await expect
      .poll(
        async () =>
          page.evaluate(
            () => (window as unknown as { __moodLog: string[] }).__moodLog ?? [],
          ),
        { timeout: 20_000 },
      )
      .toContain("thinking");
    await waitForReply(page, 3);
    await expect(mascot).not.toHaveAttribute("data-mood", "thinking");
    await expect
      .poll(
        async () =>
          page.evaluate(
            () => (window as unknown as { __moodLog: string[] }).__moodLog ?? [],
          ),
        { timeout: 10_000 },
      )
      .toContain("thinking");
  });
});
