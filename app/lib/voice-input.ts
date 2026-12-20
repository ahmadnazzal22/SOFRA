"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import type { Locale } from "./locale";

/**
 * Real speech input with the browser's built-in SpeechRecognition.
 *
 * No paid service and no keys: the browser transcribes the microphone and
 * the final transcript is handed to the conversation exactly once. Interim
 * words are only shown as a listening status, never sent.
 */
export type VoiceInput = {
  /** False when this browser has no speech recognition at all. */
  supported: boolean;
  listening: boolean;
  /** Interim (not final yet) transcript, for the on-screen status only. */
  interim: string;
  error: string | null;
  start: () => void;
  stop: () => void;
  cancel: () => void;
  toggle: () => void;
};

type RecognitionAlternative = { transcript: string; confidence?: number };
type RecognitionResult = {
  isFinal: boolean;
  [index: number]: RecognitionAlternative;
};
type RecognitionEventWithResults = {
  resultIndex?: number;
  results: ArrayLike<RecognitionResult>;
};
type RecognitionErrorEvent = { error?: string };

type RecognitionInstance = {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  maxAlternatives: number;
  onresult: ((event: RecognitionEventWithResults) => void) | null;
  onstart: (() => void) | null;
  onend: (() => void) | null;
  onerror: ((event: RecognitionErrorEvent) => void) | null;
  start: () => void;
  stop: () => void;
  abort: () => void;
};

type RecognitionConstructor = new () => RecognitionInstance;

function recognitionConstructor(): RecognitionConstructor | null {
  const w = window as unknown as {
    SpeechRecognition?: RecognitionConstructor;
    webkitSpeechRecognition?: RecognitionConstructor;
  };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

export function useVoiceInput(
  locale: Locale,
  onTranscript: (text: string) => void,
): VoiceInput {
  // Match the server render on the first client render, then flip the
  // browser capability on in an effect. A window-based initializer here
  // broke hydration for the /chat page (React regenerated the tree).
  const [supported, setSupported] = useState(false);
  useEffect(() => {
    // Defer to the next frame so the capability flip is not a synchronous
    // setState inside the effect (react-hooks/set-state-in-effect). The first
    // client render still matches the server render.
    const frame = requestAnimationFrame(() => {
      setSupported(recognitionConstructor() !== null);
    });
    return () => cancelAnimationFrame(frame);
  }, []);
  const [listening, setListening] = useState(false);
  const [interim, setInterim] = useState("");
  const [error, setError] = useState<string | null>(null);
  const recognitionRef = useRef<RecognitionInstance | null>(null);
  const cancelledRef = useRef(false);
  const sentRef = useRef(false);
  const callbackRef = useRef(onTranscript);

  useEffect(() => {
    callbackRef.current = onTranscript;
  }, [onTranscript]);

  useEffect(() => {
    return () => {
      try {
        recognitionRef.current?.abort();
      } catch {
        /* already stopped */
      }
      recognitionRef.current = null;
    };
  }, []);

  const cleanup = useCallback(() => {
    recognitionRef.current = null;
    setListening(false);
    setInterim("");
  }, []);

  const stop = useCallback(() => {
    try {
      recognitionRef.current?.stop();
    } catch {
      cleanup();
    }
  }, [cleanup]);

  const cancel = useCallback(() => {
    cancelledRef.current = true;
    try {
      recognitionRef.current?.abort();
    } catch {
      /* already stopped */
    }
    cleanup();
  }, [cleanup]);

  const start = useCallback(() => {
    const Ctor = recognitionConstructor();
    if (!Ctor) {
      setError(
        locale === "en"
          ? "Voice input is not supported in this browser. Type instead."
          : "الإدخال الصوتي غير مدعوم في هذا المتصفح. اكتب طلبك بدلاً من ذلك.",
      );
      return;
    }
    // One recording at a time; a second click while busy does nothing.
    if (recognitionRef.current) return;
    setError(null);
    setInterim("");
    cancelledRef.current = false;
    sentRef.current = false;

    let recognition: RecognitionInstance;
    try {
      recognition = new Ctor();
    } catch {
      setError(
        locale === "en"
          ? "The microphone couldn't start. Type instead."
          : "ما قدر الميكروفون يشتغل. اكتب طلبك بدلاً من ذلك.",
      );
      return;
    }
    recognition.lang = locale === "en" ? "en-US" : "ar-JO";
    recognition.interimResults = true;
    recognition.continuous = false;
    recognition.maxAlternatives = 1;

    recognition.onstart = () => {
      if (!cancelledRef.current) setListening(true);
    };
    recognition.onresult = (event) => {
      const startIndex = event.resultIndex ?? 0;
      let interimText = "";
      for (let i = startIndex; i < event.results.length; i++) {
        const result = event.results[i];
        const transcript = result?.[0]?.transcript?.trim() ?? "";
        if (!transcript) continue;
        if (result.isFinal) {
          // Send the final transcript exactly once per recording.
          if (!sentRef.current && !cancelledRef.current) {
            sentRef.current = true;
            callbackRef.current(transcript);
          }
        } else {
          interimText += transcript;
        }
      }
      if (interimText) setInterim(interimText);
    };
    recognition.onerror = (event) => {
      const code = event.error ?? "";
      if (cancelledRef.current || code === "aborted") {
        cleanup();
        return;
      }
      cleanup();
      if (code === "not-allowed" || code === "service-not-allowed") {
        setError(
          locale === "en"
            ? "Microphone permission was denied. Allow it, or type your order."
            : "تم رفض إذن الميكروفون. اسمح به أو اكتب طلبك.",
        );
      } else if (code === "audio-capture") {
        setError(
          locale === "en"
            ? "No microphone was found. Type your order instead."
            : "ما لقينا ميكروفون. اكتب طلبك بدلاً من ذلك.",
        );
      } else if (code === "no-speech") {
        setError(
          locale === "en"
            ? "I didn't hear anything. Tap the microphone and speak again."
            : "ما سمعت شيئاً. اضغط الميكروفون وتحدّث مرة ثانية.",
        );
      } else if (code === "network") {
        setError(
          locale === "en"
            ? "Voice recognition needs a connection here. Type instead."
            : "التعرف الصوتي يحتاج اتصالاً هنا. اكتب طلبك بدلاً من ذلك.",
        );
      } else {
        setError(
          locale === "en"
            ? "Recording stopped unexpectedly. You can type instead."
            : "توقف التسجيل فجأة. تقدر تكتب طلبك بدلاً من ذلك.",
        );
      }
    };
    recognition.onend = () => {
      cleanup();
    };

    recognitionRef.current = recognition;
    try {
      recognition.start();
      // Some engines fire onstart late; show the listening state right away.
      if (!cancelledRef.current) setListening(true);
    } catch {
      cleanup();
      setError(
        locale === "en"
          ? "The microphone couldn't start. Type instead."
          : "ما قدر الميكروفون يشتغل. اكتب طلبك بدلاً من ذلك.",
      );
    }
  }, [cleanup, locale]);

  const toggle = useCallback(() => {
    if (recognitionRef.current) stop();
    else start();
  }, [start, stop]);

  return { supported, listening, interim, error, start, stop, cancel, toggle };
}
