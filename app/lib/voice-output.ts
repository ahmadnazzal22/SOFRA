"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import type { Locale } from "./locale";

/**
 * Real spoken replies with the browser's built-in text-to-speech.
 *
 * No paid service and no keys: the browser speaks the assistant's own words.
 * Arabic uses an Arabic voice when the system provides one (Jordanian first),
 * otherwise the browser default voice with an Arabic language tag.
 */
export type VoiceOutput = {
  /** False when this browser has no speech synthesis at all. */
  supported: boolean;
  /** Turn id currently being spoken, or null. */
  speakingTurnId: string | null;
  /** Turn id spoken most recently (so the button can offer a replay). */
  lastSpokenTurnId: string | null;
  error: string | null;
  speak: (turnId: string, text: string) => void;
  stop: () => void;
};

function pickVoice(lang: string): SpeechSynthesisVoice | null {
  const voices = window.speechSynthesis.getVoices();
  const wanted = lang.split("-")[0]?.toLowerCase() ?? "ar";
  const exact = voices.find((v) => v.lang?.toLowerCase() === lang.toLowerCase());
  if (exact) return exact;
  const sameLanguage = voices.find((v) =>
    v.lang?.toLowerCase().startsWith(wanted),
  );
  return sameLanguage ?? voices.find((v) => v.default) ?? null;
}

export function useVoiceOutput(locale: Locale): VoiceOutput {
  // Match the server render on the first client render, then flip the
  // browser capability on in an effect. A window-based initializer here
  // broke hydration for the /chat page (React regenerated the tree).
  const [supported, setSupported] = useState(false);
  useEffect(() => {
    // Defer to the next frame so the capability flip is not a synchronous
    // setState inside the effect (react-hooks/set-state-in-effect). The first
    // client render still matches the server render.
    const frame = requestAnimationFrame(() => {
      setSupported("speechSynthesis" in window);
    });
    return () => cancelAnimationFrame(frame);
  }, []);
  const [speakingTurnId, setSpeakingTurnId] = useState<string | null>(null);
  const [lastSpokenTurnId, setLastSpokenTurnId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const turnRef = useRef<string | null>(null);

  useEffect(() => {
    // Voices often load after the first paint; re-read once they arrive.
    const onVoices = () => {};
    window.speechSynthesis?.addEventListener?.("voiceschanged", onVoices);
    return () => {
      window.speechSynthesis?.removeEventListener?.("voiceschanged", onVoices);
      window.speechSynthesis?.cancel?.();
    };
  }, []);

  const stop = useCallback(() => {
    turnRef.current = null;
    setSpeakingTurnId(null);
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
  }, []);

  const speak = useCallback(
    (turnId: string, text: string) => {
      const clean = text.trim();
      if (!clean) return;
      if (!("speechSynthesis" in window)) {
        setError(
          locale === "en"
            ? "Spoken replies are not supported in this browser."
            : "الرد الصوتي غير مدعوم في هذا المتصفح.",
        );
        return;
      }
      setError(null);
      // A new reply always replaces anything still speaking.
      window.speechSynthesis.cancel();
      turnRef.current = turnId;
      const utterance = new SpeechSynthesisUtterance(clean);
      utterance.lang = locale === "en" ? "en-US" : "ar-JO";
      const voice = pickVoice(utterance.lang);
      if (voice) utterance.voice = voice;
      utterance.rate = 1;
      utterance.pitch = 1;
      utterance.onstart = () => {
        if (turnRef.current === turnId) setSpeakingTurnId(turnId);
      };
      utterance.onend = () => {
        if (turnRef.current === turnId) {
          turnRef.current = null;
          setSpeakingTurnId(null);
          setLastSpokenTurnId(turnId);
        }
      };
      utterance.onerror = (event) => {
        if (turnRef.current !== turnId) return;
        turnRef.current = null;
        setSpeakingTurnId(null);
        if (event.error !== "interrupted" && event.error !== "canceled") {
          setError(
            locale === "en"
              ? "The spoken reply couldn't play. Try again, or read the text."
              : "ما قدر الصوت يشتغل. جرّب مرة ثانية أو اقرأ النص.",
          );
        }
      };
      try {
        window.speechSynthesis.speak(utterance);
        // Some engines never fire onstart in headless/minimal environments.
        // Show the stop control right away; onend/onerror clears it.
        setSpeakingTurnId(turnId);
        setLastSpokenTurnId(turnId);
      } catch {
        turnRef.current = null;
        setSpeakingTurnId(null);
        setError(
          locale === "en"
            ? "The spoken reply couldn't play. Try again, or read the text."
            : "ما قدر الصوت يشتغل. جرّب مرة ثانية أو اقرأ النص.",
        );
      }
    },
    [locale],
  );

  return { supported, speakingTurnId, lastSpokenTurnId, error, speak, stop };
}
