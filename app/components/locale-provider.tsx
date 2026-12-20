"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useSyncExternalStore,
  type ReactNode,
} from "react";

import {
  DEFAULT_LOCALE,
  LOCALES,
  directionOf,
  translate,
  type Direction,
  type Locale,
  type MessageKey,
} from "@/lib/i18n";

const STORAGE_KEY = "sofra.locale";
const LOCALE_CHANGE = "sofra-locale-change";

export type Translate = (
  key: MessageKey,
  params?: Record<string, string | number>,
) => string;

interface LocaleContextValue {
  locale: Locale;
  dir: Direction;
  setLocale: (locale: Locale) => void;
  toggleLocale: () => void;
  t: Translate;
}

const LocaleContext = createContext<LocaleContextValue | null>(null);

function isLocale(value: string | null): value is Locale {
  return value !== null && (LOCALES as string[]).includes(value);
}

/**
 * Locale is an external store rather than effect-managed state: React reads it
 * with `useSyncExternalStore`, so the server renders the default locale, the
 * client picks up the stored choice after hydration, and nothing has to call
 * `setState` from inside an effect.
 */
let cachedLocale: Locale = DEFAULT_LOCALE;
const listeners = new Set<() => void>();

function readLocale(): Locale {
  try {
    const stored = window.localStorage.getItem(STORAGE_KEY);
    if (isLocale(stored)) cachedLocale = stored;
  } catch {
    /* storage unavailable */
  }
  return cachedLocale;
}

function subscribeToLocale(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function writeLocale(next: Locale): void {
  cachedLocale = next;
  try {
    window.localStorage.setItem(STORAGE_KEY, next);
  } catch {
    /* storage unavailable */
  }
  for (const listener of listeners) listener();
}

const serverLocale = (): Locale => DEFAULT_LOCALE;

export function LocaleProvider({ children }: { children: ReactNode }) {
  const locale = useSyncExternalStore(
    subscribeToLocale,
    readLocale,
    serverLocale,
  );

  // DOM side effect only (direction, lang and persistence).
  useEffect(() => {
    document.documentElement.lang = locale;
    document.documentElement.dir = directionOf(locale);
  }, [locale]);

  // Sync with app/lib/locale.tsx and other locale consumers via window events.
  useEffect(() => {
    const onChange = (event: CustomEvent<{ locale: Locale }>) => {
      writeLocale(event.detail.locale);
    };
    const onStorage = (event: StorageEvent) => {
      if (event.key === STORAGE_KEY) {
        const stored = event.newValue === "en" ? "en" : "ar";
        writeLocale(stored);
      }
    };
    window.addEventListener(LOCALE_CHANGE, onChange as EventListener);
    window.addEventListener("storage", onStorage);
    return () => {
      window.removeEventListener(LOCALE_CHANGE, onChange as EventListener);
      window.removeEventListener("storage", onStorage);
    };
  }, []);

  const setLocale = useCallback((next: Locale) => writeLocale(next), []);
  const toggleLocale = useCallback(
    () => writeLocale(cachedLocale === "ar" ? "en" : "ar"),
    [],
  );

  const t = useCallback<Translate>(
    (key, params) => translate(locale, key, params),
    [locale],
  );

  const value = useMemo<LocaleContextValue>(
    () => ({ locale, dir: directionOf(locale), setLocale, toggleLocale, t }),
    [locale, setLocale, toggleLocale, t],
  );

  return <LocaleContext.Provider value={value}>{children}</LocaleContext.Provider>;
}

export function useI18n(): LocaleContextValue {
  const value = useContext(LocaleContext);
  if (!value) throw new Error("useI18n must be used within a LocaleProvider");
  return value;
}
