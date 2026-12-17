"use client";

import {
  ArrowUp,
  Languages,
  LocateFixed,
  MapPin,
  Mic,
  ShoppingBag,
  Sparkles,
  Square,
  Volume2,
  VolumeX,
  X,
} from "lucide-react";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { useCart } from "@/app/lib/cart";
import { respond, type Card, type Chip, type ConversationContext } from "@/app/lib/conversation";
import { askAssistant, type AssistantHistoryMessage } from "@/app/lib/assistant-live";
import { interpretMessage } from "@/app/lib/conversation-intent";
import { ACTIVE_STATUSES, createOrder, fetchOrders, requestCancellation } from "@/app/lib/orders";
import { requestJson } from "@/app/lib/api";
import { useLocale, type Locale } from "@/app/lib/locale";
import { useVoiceInput } from "@/app/lib/voice-input";
import { useVoiceOutput } from "@/app/lib/voice-output";
import { useSession } from "@/app/lib/session";
import type { Branch, CustomerOrder } from "@/app/lib/types";
import { Wordmark } from "@/app/components/brand/wordmark";
import { Button } from "@/app/components/ui/button";
import { AccountMenu } from "@/app/components/account/account-menu";
import { WelcomeProfile } from "@/app/components/account/welcome-profile";
import {
  BranchResults,
  CartCard,
  DishResults,
  MenuCard,
  OrderCards,
  QuoteCard,
} from "./cards";
import { BotStage, type StageMood } from "./bot-stage";
import { KitchenScene, pickSceneOrder, sceneOrderFrom, type SceneOrder } from "./kitchen-scene";
import "./conversation.css";
import { cssNamespace } from "@/app/lib/css";

const s = cssNamespace("cnv-");

type Turn = {
  id: string;
  role: "user" | "assistant";
  text: string;
  cards?: Card[];
  chips?: Chip[];
  failed?: boolean;
  /** Where the words came from. Never show fixed text as model output. */
  source?: "ai" | "system";
  /** True when the model was unavailable and the catalog reply is shown. */
  fallback?: boolean;
  model?: string | null;
};

/** Transactional turns must use the real server result, not model text. */
const STRUCTURED_ACTIONS = new Set(["medical", "cart", "checkout", "track", "cancel", "menu"]);

function historyForModel(turns: Turn[]): AssistantHistoryMessage[] {
  const usable = turns.filter((turn) => turn.id !== "opening").slice(-8);
  const history: AssistantHistoryMessage[] = [];
  for (let index = 0; index + 1 < usable.length; index += 2) {
    const user = usable[index];
    const assistant = usable[index + 1];
    if (user.role !== "user" || assistant.role !== "assistant") continue;
    history.push({ role: "user", content: user.text });
    history.push({ role: "assistant", content: assistant.text });
  }
  return history.slice(-8);
}

function openingTurn(locale: Locale, name = ""): Turn {
  const greeting = name
    ? locale === "en"
      ? `Welcome to SOFRA, ${name}. `
      : `أهلاً بك في سُفرة يا ${name}. `
    : locale === "en"
      ? "Welcome to SOFRA. "
      : "أهلاً بك في سُفرة. ";
  const intro =
    locale === "en"
      ? "I sit between you and the published branch menus: tell me what you crave, your budget, or where your order is — I search for real and show the results here."
      : "أنا الواجهة اللي بينك وبين قوائم الفروع المنشورة: قل لي وش تشتهي، ميزانيتك، أو وين طلبك — وأنا أبحث فعلياً وأعرض النتائج هنا.";
  return {
    id: "opening",
    role: "assistant",
    text: `${greeting}${intro}`,
    chips:
      locale === "en"
        ? [
            { label: "A burger for two", message: "a burger for two" },
            { label: "Something nearby", message: "recommend a nearby restaurant" },
            { label: "Where is my order?", message: "where is my order?" },
          ]
        : [
            { label: "بدي برجر لشخصين", message: "بدي برجر لشخصين" },
            { label: "اقترح مطعماً قريباً", message: "اقترح مطعماً قريباً" },
            { label: "وين طلبي؟", message: "وين طلبي؟" },
          ],
  };
}

let counter = 0;
const nextId = () => `turn-${Date.now()}-${counter++}`;
const THREAD_KEY = "sofra.thread";
// A thread belongs to one account. Without the user id in the key, a second
// customer signing in on the same tab would read the first customer's turns.
const threadKeyFor = (userId: string) => `${THREAD_KEY}:${userId}`;
const MAX_SAVED_TURNS = 120;
// Turns written before the account is known (the session may still be loading).
const PENDING_THREAD_KEY = "sofra.thread:pending";

const STATUS_EN: Record<string, string> = {
  pending: "waiting for the restaurant",
  accepted: "accepted",
  preparing: "preparing",
  ready: "ready",
  out_for_delivery: "out for delivery",
  delivered: "delivered",
  rejected: "rejected",
  cancelled: "cancelled",
};

const STATUS_AR: Record<string, string> = {
  pending: "بانتظار قبول المطعم",
  accepted: "مقبول",
  preparing: "قيد التحضير",
  ready: "جاهز",
  out_for_delivery: "في الطريق إليك",
  delivered: "تم التسليم",
  rejected: "مرفوض",
  cancelled: "ملغى",
};

/** Only report what the backend returned: either a final state or a request state. */
function cancellationResult(order: CustomerOrder, locale: Locale): string {
  const status = (locale === "en" ? STATUS_EN : STATUS_AR)[order.status] ?? order.status;
  if (order.status === "cancelled") {
    return locale === "en"
      ? `The order is now ${status}.`
      : `حالة الطلب الآن: ${status}.`;
  }
  if (order.cancel_request_status) {
    return locale === "en"
      ? `The cancellation request is ${order.cancel_request_status}; the order is still ${status}.`
      : `حالة طلب الإلغاء: ${order.cancel_request_status}، وحالة الطلب ما زالت ${status}.`;
  }
  return locale === "en"
    ? `The order status is now ${status}.`
    : `حالة الطلب الآن: ${status}.`;
}

function isTurn(value: unknown): value is Turn {
  if (typeof value !== "object" || value === null) return false;
  const candidate = value as Record<string, unknown>;
  return (
    typeof candidate.id === "string" &&
    (candidate.role === "user" || candidate.role === "assistant") &&
    typeof candidate.text === "string"
  );
}

/**
 * The backend titles a menu as "منيو مطاعم <name>". When the name already
 * starts with "مطاعم", the title would read "مطاعم مطاعم". Collapse the
 * duplicate for display only; stored restaurant names stay unchanged.
 */
function menuTitle(text: string): string {
  return text.replace(/(مطاعم|مطعم)\s+\1/gu, "$1");
}

export function ConversationApp() {
  const session = useSession();
  const cart = useCart();
  const router = useRouter();
  const { locale, t, toggle } = useLocale();
  const userName = session.user?.full_name?.trim() ?? "";
  const [welcomeCompleted, setWelcomeCompleted] = useState(false);
  const needsProfile =
    !welcomeCompleted &&
    session.user !== null &&
    (!session.user.full_name?.trim() || session.user.profile_completed === false);
  const [turns, setTurns] = useState<Turn[]>(() => [openingTurn(locale)]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [quoteBusy, setQuoteBusy] = useState(false);
  const [locationOpen, setLocationOpen] = useState(false);
  const [geoError, setGeoError] = useState("");
  const restoredKeysRef = useRef<Set<string>>(new Set());
  const [sceneOrder, setSceneOrder] = useState<SceneOrder | null>(null);
  const [sceneHidden, setSceneHidden] = useState(false);
  const [autoSpeak, setAutoSpeak] = useState(false);
  const voiceSpokenRef = useRef<Set<string>>(new Set());
  // A state flag updates after render, so two quick Enter presses can both
  // reach `send`. This ref blocks the second one in the same tick.
  const sendingRef = useRef(false);
  const endRef = useRef<HTMLDivElement | null>(null);
  const composerRef = useRef<HTMLTextAreaElement | null>(null);
  const sheetRef = useRef<HTMLDivElement | null>(null);

  // Restore the thread after a reload. The conversation is the page itself, so
  // a refresh that wiped it would read as a lost order. The snapshot is keyed by
  // account and only ever written for the account that owns it.
  const userId = session.user?.id ?? null;
  const threadKey = userId ? threadKeyFor(userId) : null;
  // Latest-value refs for the pagehide snapshot: a passive effect may not have
  // run yet when a fast reload starts, but the rendered turns are already
  // current here.
  const latestTurnsRef = useRef(turns);
  latestTurnsRef.current = turns;
  const threadKeyRef = useRef(threadKey);
  threadKeyRef.current = threadKey;

  // Restore the thread once per account. This is an effect, not a render-phase
  // update: a state update during render can drop a turn added by an async
  // reply. The write-through below always targets the pending key until the
  // account's snapshot has actually been read, so a save never races the read.
  useEffect(() => {
    if (!threadKey) return;
    if (restoredKeysRef.current.has(threadKey)) return;
    let restored: Turn[] = [];
    try {
      // Drop the pre-account key once, so old shared snapshots cannot leak.
      window.sessionStorage.removeItem(THREAD_KEY);
      const raw = window.sessionStorage.getItem(threadKey);
      if (raw) {
        const parsed: unknown = JSON.parse(raw);
        if (Array.isArray(parsed)) restored = parsed.filter(isTurn);
      }
      if (restored.length <= 1) {
        const pending = window.sessionStorage.getItem(PENDING_THREAD_KEY);
        if (pending) {
          const parsed: unknown = JSON.parse(pending);
          const adopted = Array.isArray(parsed) ? parsed.filter(isTurn) : [];
          if (adopted.length > restored.length) restored = adopted;
        }
      }
      window.sessionStorage.removeItem(PENDING_THREAD_KEY);
    } catch {
      // A malformed snapshot is simply ignored.
    }
    restoredKeysRef.current.add(threadKey);
    // Never replace a thread that already grew in this tab: an adopted pending
    // snapshot can be one turn shorter than the replies now on screen.
    if (restored.length > latestTurnsRef.current.length) setTurns(restored);
  }, [threadKey]);

  // Write-through during render so the snapshot is stored before the browser
  // can show (and reload) a new turn. Until the account's snapshot is read,
  // writes go to the pending key; adoption above then keeps the longer thread.
  if (typeof window !== "undefined" && turns.length > 1) {
    const writeKey =
      threadKey && restoredKeysRef.current.has(threadKey)
        ? threadKey
        : PENDING_THREAD_KEY;
    try {
      window.sessionStorage.setItem(
        writeKey,
        JSON.stringify(turns.slice(-MAX_SAVED_TURNS)),
      );
    } catch {
      // Storage may be full or blocked; the thread still works in memory.
    }
  }

  useEffect(() => {
    // A reload can start before the effect above writes the last turn. The
    // pagehide snapshot reads the rendered values through refs, so it is never
    // one render behind.
    const persist = () => {
      const turnsNow = latestTurnsRef.current;
      if (turnsNow.length <= 1) return;
      const key =
        threadKeyRef.current &&
        restoredKeysRef.current.has(threadKeyRef.current)
          ? threadKeyRef.current
          : PENDING_THREAD_KEY;
      try {
        window.sessionStorage.setItem(
          key,
          JSON.stringify(turnsNow.slice(-MAX_SAVED_TURNS)),
        );
      } catch {
        // Storage may be full or blocked; the thread still works in memory.
      }
    };
    window.addEventListener("pagehide", persist);
    return () => window.removeEventListener("pagehide", persist);
  }, []);

  // Keep the greeting in the active language while the thread is untouched,
  // and greet the customer by the name saved on their profile (once).
  useEffect(() => {
    setTurns((current) =>
      current.length === 1 && current[0].id === "opening"
        ? [openingTurn(locale, userName)]
        : current,
    );
  }, [locale, userName]);

  useEffect(() => {
    if (!session.busy && !session.user) {
      router.replace("/signin");
    }
  }, [session.busy, session.user, router]);

  const voiceOutput = useVoiceOutput(locale);

  useEffect(() => {
    endRef.current?.scrollIntoView({ block: "end", behavior: "smooth" });
  }, [turns, busy]);

  // The location sheet is modal: Escape closes it, focus moves into it and is
  // returned to whatever opened it.
  useEffect(() => {
    if (!locationOpen) return;
    const previouslyFocused = document.activeElement as HTMLElement | null;
    sheetRef.current?.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopImmediatePropagation();
        setLocationOpen(false);
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      previouslyFocused?.focus?.();
    };
  }, [locationOpen]);

  // The scene is only ever fed by an order the backend returned in a card, so
  // it cannot appear before confirmation or invent a status.
  useEffect(() => {
    let latest: SceneOrder | null = null;
    for (const turn of turns) {
      for (const card of turn.cards ?? []) {
        if (card.kind === "orders") {
          const picked = pickSceneOrder(card.orders);
          if (picked) latest = sceneOrderFrom(picked);
        }
      }
    }
    if (!latest) return;
    setSceneOrder((current) =>
      current && current.id === latest.id && current.status === latest.status
        ? current
        : latest,
    );
  }, [turns]);

  // Follow the real order while it is still in flight. Nothing advances here:
  // the scene changes only when the backend reports a different status.
  useEffect(() => {
    if (!sceneOrder) return;
    if (!ACTIVE_STATUSES.includes(sceneOrder.status)) return;
    const orderId = sceneOrder.id;
    let active = true;
    const poll = async () => {
      if (document.visibilityState !== "visible") return;
      try {
        const orders = await fetchOrders(10);
        if (!active) return;
        const updated = orders.find((order) => order.id === orderId);
        if (!updated) return;
        setSceneOrder((current) =>
          current && current.id === orderId
            ? sceneOrderFrom(updated)
            : current,
        );
      } catch {
        // A transient failure keeps the last confirmed status on screen.
      }
    };
    const timer = window.setInterval(() => void poll(), 20000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [sceneOrder]);

  const sendRef = useRef<(message: string) => Promise<void>>(async () => undefined);

  const voiceInput = useVoiceInput(locale, (text) => {
    void sendRef.current(text);
  });

  const context: ConversationContext = {
    location: cart.location,
    cart: {
      lines: cart.lines,
      count: cart.count,
      subtotal: cart.subtotal,
      currency: cart.currency,
      branchId: cart.branchId,
      branchName: cart.branchName,
    },
  };

  const send = useCallback(
    async (message: string) => {
      const text = message.trim();
      if (!text || sendingRef.current) return;
      sendingRef.current = true;
      setInput("");
      setBusy(true);
      setTurns((current) => [...current, { id: nextId(), role: "user", text }]);
      const intent = interpretMessage(text);
      const history = historyForModel(turns);
      const quickPromise = respond(text, context, locale).catch(() => null);
      try {
        if (STRUCTURED_ACTIONS.has(intent.action)) {
          const quick = await quickPromise;
          setTurns((current) => [
            ...current,
            {
              id: nextId(),
              role: "assistant",
              text:
                quick?.text ??
                (locale === "en"
                  ? "The request couldn't be completed. Try again."
                  : "تعذّر إكمال الطلب. جرّب مرة ثانية."),
              cards: quick?.cards,
              chips: quick?.chips,
              source: "system",
            },
          ]);
          return;
        }

        const [quickResult, aiResult] = await Promise.allSettled([
          quickPromise,
          askAssistant(text, history),
        ]);
        const quick = quickResult.status === "fulfilled" ? quickResult.value : null;
        const ai = aiResult.status === "fulfilled" ? aiResult.value : null;

        if (ai && ai.answer.trim()) {
          // Only label words the model actually wrote. Grounded/policy text is
          // shown as a SOFRA result, even when a local model ran the tool call.
          const fromModel =
            ai.provider !== "deterministic" && ai.answerSource === "model";
          setTurns((current) => [
            ...current,
            {
              id: nextId(),
              role: "assistant",
              text: ai.answer,
              // Only dish results match a model answer that names dishes. A
              // branch card under a dish recommendation would contradict it.
              // A price bound is enforced by the backend answer; the quick
              // result does not parse it, so its cards must not be shown.
              cards:
                intent.action === "search" &&
                !/(?:أكثر|اكثر|أقل|اقل)\s+من\s+\d/.test(text)
                  ? quick?.cards
                  : undefined,
              chips: quick?.chips,
              source: fromModel ? "ai" : "system",
              model: fromModel ? ai.model : null,
            },
          ]);
          return;
        }

        if (quick) {
          // Honest fallback: the same real catalog reply, clearly labelled as a
          // quick result rather than model output.
          setTurns((current) => [
            ...current,
            {
              id: nextId(),
              role: "assistant",
              text: quick.text,
              cards: quick.cards,
              chips: quick.chips,
              source: "system",
              fallback: true,
            },
          ]);
          return;
        }

        throw aiResult.status === "rejected" ? aiResult.reason : new Error("assistant");
      } catch {
        setTurns((current) => [
          ...current,
          {
            id: nextId(),
            role: "assistant",
            failed: true,
            text:
              locale === "en"
                ? "The assistant could not answer now. Try again."
                : "ما قدر المساعد يجاوبك هلأ. جرّب مرة ثانية.",
          },
        ]);
      } finally {
        sendingRef.current = false;
        setBusy(false);
        composerRef.current?.focus();
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [
      locale,
      turns,
      cart.lines,
      cart.location,
      cart.count,
      cart.subtotal,
      cart.currency,
      cart.branchId,
      cart.branchName,
    ],
  );

  const openMenu = useCallback(
    async (branch: Branch) => {
      setBusy(true);
      setTurns((current) => [
        ...current,
        {
          id: nextId(),
          role: "user",
          text: locale === "en" ? `show the menu for ${branch.name}` : `اعرض قائمة ${branch.name}`,
        },
      ]);
      try {
        const { fetchBranchMenu, fetchOpeningHours } = await import("@/app/lib/catalog");
        const [menus, hours] = await Promise.all([
          fetchBranchMenu(branch.id),
          fetchOpeningHours(branch.id).catch(() => []),
        ]);
        setTurns((current) => [
          ...current,
          {
            id: nextId(),
            role: "assistant",
            text:
              locale === "en"
                ? `Here is the ${branch.name} menu. Prices and availability are published by the branch itself.`
                : `هاي قائمة ${branch.name}. الأسعار والتوفّر منشورة من الفرع نفسه.`,
            cards: [{ kind: "menu", branch, menus, hours }],
            chips: [
              { label: locale === "en" ? "My cart" : "سلتي", message: locale === "en" ? "my cart" : "سلتي" },
            ],
          },
        ]);
      } catch (error) {
        setTurns((current) => [
          ...current,
          {
            id: nextId(),
            role: "assistant",
            failed: true,
            text:
              error instanceof Error
                ? error.message
                : locale === "en"
                  ? "Couldn't load the menu."
                  : "تعذّر تحميل القائمة.",
          },
        ]);
      } finally {
        setBusy(false);
      }
    },
    [locale],
  );

  useEffect(() => {
    sendRef.current = send;
  }, [send]);

  useEffect(() => {
    if (!autoSpeak || !voiceOutput.supported) return;
    for (const turn of turns) {
      if (turn.role !== "assistant" || turn.id === "opening" || turn.failed) continue;
      if (!turn.text.trim() || voiceSpokenRef.current.has(turn.id)) continue;
      voiceSpokenRef.current.add(turn.id);
      voiceOutput.speak(turn.id, turn.text);
    }
  }, [autoSpeak, turns, voiceOutput]);

  const confirmOrder = useCallback(
    async (quoteTotal: string) => {
      if (!cart.branchId || !cart.location || cart.lines.length === 0) return;
      setQuoteBusy(true);
      try {
        const order = await createOrder(
          {
            branch_id: cart.branchId,
            items: cart.lines.map((line) => ({ item_id: line.itemId, quantity: line.quantity })),
            delivery_address: cart.location.label,
            latitude: cart.location.latitude,
            longitude: cart.location.longitude,
          },
          crypto.randomUUID(),
          quoteTotal,
        );
        cart.clear();
        setTurns((current) => [
          ...current,
          {
            id: nextId(),
            role: "assistant",
            text:
              locale === "en"
                ? `Order ${order.id.slice(0, 8)} is confirmed. It's now waiting for the restaurant to review it — ask me “where is my order?” any time.`
                : `تم تأكيد طلبك رقم ${order.id.slice(0, 8)}. حالته الآن: قيد المراجعة عند المطعم. تقدر تسألني «وين طلبي؟» في أي وقت.`,
            cards: [{ kind: "orders", orders: [order] }],
            chips: [
              {
                label: locale === "en" ? "Where is my order?" : "وين طلبي؟",
                message: locale === "en" ? "where is my order?" : "وين طلبي؟",
              },
            ],
          },
        ]);
      } catch (error) {
        setTurns((current) => [
          ...current,
          {
            id: nextId(),
            role: "assistant",
            failed: true,
            text:
              error instanceof Error
                ? error.message
                : locale === "en"
                  ? "Couldn't confirm the order."
                  : "تعذّر تأكيد الطلب.",
          },
        ]);
      } finally {
        setQuoteBusy(false);
      }
    },
    [cart, locale],
  );

  const cancelOrder = useCallback(
    async (orderId: string, reason: string) => {
      try {
        const updated: CustomerOrder = await requestCancellation(orderId, reason);
        setTurns((current) => [
          ...current.map((turn) =>
            turn.cards
              ? {
                  ...turn,
                  cards: turn.cards.map((card) =>
                    card.kind === "orders"
                      ? {
                          ...card,
                          orders: card.orders.map((item) =>
                            item.id === orderId ? updated : item,
                          ),
                        }
                      : card,
                  ),
                }
              : turn,
          ),
          {
            id: nextId(),
            role: "assistant",
            text: cancellationResult(updated, locale),
          },
        ]);
      } catch (error) {
        setTurns((current) => [
          ...current,
          {
            id: nextId(),
            role: "assistant",
            failed: true,
            text:
              error instanceof Error
                ? error.message
                : locale === "en"
                  ? "Couldn't send the cancellation request."
                  : "تعذّر إرسال طلب الإلغاء.",
          },
        ]);
      }
    },
    [locale],
  );

  const setLocation = useCallback(() => {
    setGeoError("");
    if (!navigator.geolocation) {
      setGeoError(t("sheet.denied"));
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (position) => {
        cart.setLocation({
          latitude: position.coords.latitude,
          longitude: position.coords.longitude,
          label: locale === "en" ? "My current location" : "موقعي الحالي",
        });
        setLocationOpen(false);
      },
      () => setGeoError(t("sheet.denied")),
      { timeout: 8000 },
    );
  }, [cart, locale, t]);

  const logout = useCallback(async () => {
    await requestJson("/api/session/logout", { method: "POST" }).catch(() => undefined);
    cart.clear();
    try {
      window.sessionStorage.removeItem(THREAD_KEY);
      window.sessionStorage.removeItem(PENDING_THREAD_KEY);
      window.sessionStorage.removeItem("sofra.google.attempt");
      if (threadKey) window.sessionStorage.removeItem(threadKey);
    } catch {
      // Nothing to clear.
    }
    router.replace("/signin");
  }, [cart, router, threadKey]);

  const onChip = (chip: Chip) => {
    if (chip.action === "location") {
      setLocationOpen(true);
      return;
    }
    if (chip.message) void send(chip.message);
  };

  const lastAssistant = [...turns].reverse().find((turn) => turn.role === "assistant");
  const stageLine = lastAssistant?.text ?? t("composer.hint");
  const quoteShown = turns.some((turn) => turn.cards?.some((card) => card.kind === "quote"));
  const mood: StageMood = busy
    ? "thinking"
    : voiceInput.listening
      ? "listening"
      : lastAssistant?.failed
      ? "sorry"
      : sceneOrder?.status === "delivered" || sceneOrder?.status === "ready"
        ? "happy"
        : voiceOutput.speakingTurnId || autoSpeak
          ? "happy"
          : quoteShown
          ? "carrying"
          : "idle";

  return (
    <div className={s.shell}>
      <h1 className="sr-only">{t("page.title")}</h1>
      <header className={s.topbar}>
        <Wordmark />
        <div className={s.topActions}>
          <button
            type="button"
            className={s.topChip}
            onClick={() => setLocationOpen(true)}
            aria-label={
              cart.location
                ? t("nav.locationAria", { label: cart.location.label })
                : t("nav.location")
            }
          >
            <MapPin size={15} aria-hidden="true" />
            <span>{cart.location ? cart.location.label : t("nav.location")}</span>
          </button>
          <button
            type="button"
            className={s.topChip}
            onClick={() => void send(locale === "en" ? "my cart" : "سلتي")}
            aria-label={
              cart.count > 0 ? t("nav.cartAria", { n: cart.count }) : t("nav.cart")
            }
          >
            <ShoppingBag size={15} aria-hidden="true" />
            <span>{cart.count > 0 ? t("nav.cartCount", { n: cart.count }) : t("nav.cart")}</span>
            {cart.count > 0 ? <span className={s.cartBadge}>{cart.count}</span> : null}
          </button>
          <button
            type="button"
            className={s.topChip}
            onClick={toggle}
            aria-label={`${t("lang.switch")} — ${t("lang.switchLabel")}`}
          >
            <Languages size={15} aria-hidden="true" />
            <span>{t("lang.switch")}</span>
          </button>
          <div className={s.accountWrap}>
            {session.user ? (
              <AccountMenu
                user={session.user}
                locale={locale}
                onLogout={() => void logout()}
                onProfileUpdated={async () => { await session.refresh(); }}
              />
            ) : null}
          </div>
        </div>
      </header>

      <div className={s.body}>
        <aside className={s.rail} aria-label={t("thread.aria")}>
          {sceneOrder && !sceneHidden ? (
            <KitchenScene
              order={sceneOrder}
              locale={locale}
              onDismiss={() => setSceneHidden(true)}
            />
          ) : null}

          <BotStage
            mood={mood}
            locale={locale}
            line={stageLine}
            chips={
              turns.every((turn) => turn.role === "assistant")
                ? turns[turns.length - 1]?.chips
                : undefined
            }
            onChip={onChip}
            cartCount={cart.count}
            onCart={() => void send(locale === "en" ? "my cart" : "سلتي")}
          />
        </aside>

        <section
          className={s.thread}
          role="log"
          aria-label={t("thread.aria")}
          aria-live="polite"
          aria-relevant="additions"
          aria-busy={busy}
        >
          {turns.map((turn) => (
            <article
              key={turn.id}
              className={`${s.turn} ${turn.role === "user" ? s.turnUser : s.turnAssistant}`}
            >
              {turn.role === "assistant" ? (
                <span className={s.assistantMark} aria-hidden="true">
                  <Sparkles size={15} />
                </span>
              ) : null}
              <div className={s.turnBody}>
                {turn.id === "opening" ? (
                  <div className={s.heroCard}>
                    <p className={s.heroEyebrow}>
                      <Sparkles size={14} aria-hidden="true" /> SOFRA · مساعد الطلب
                    </p>
                    <h2 className={s.heroTitle}>
                      {locale === "en" ? "What are you craving?" : "ماذا تشتهي؟"}
                    </h2>
                    <p className={s.heroText}>{turn.text}</p>
                    <div className={s.heroScene} aria-hidden="true" />
                  </div>
                ) : (
                  <p className={`${s.bubble} ${turn.failed ? s.bubbleError : ""}`}>{menuTitle(turn.text)}</p>
                )}

                {turn.role === "assistant" && turn.source ? (
                  <p className={s.turnSource}>
                    <span aria-hidden="true">●</span>
                    {turn.source === "ai"
                      ? locale === "en"
                        ? `Local model${turn.model ? ` · ${turn.model}` : ""}`
                        : `نموذج محلي${turn.model ? ` · ${turn.model}` : ""}`
                      : turn.fallback
                        ? locale === "en"
                          ? "Quick catalog reply — the model did not answer"
                          : "رد سريع من الكتالوج — النموذج ما جاوب"
                        : locale === "en"
                          ? "Direct SOFRA result"
                          : "نتيجة مباشرة من سُفرة"}
                  </p>
                ) : null}

                {turn.role === "assistant" && turn.id !== "opening" && turn.text.trim() && voiceOutput.supported ? (
                  <div className={s.turnActions}>
                    {voiceOutput.speakingTurnId === turn.id ? (
                      <button
                        type="button"
                        className={s.turnVoiceBtn}
                        onClick={voiceOutput.stop}
                        aria-label={t("voice.stop")}
                      >
                        <Square size={13} aria-hidden="true" />
                        <span>{t("voice.stop")}</span>
                      </button>
                    ) : (
                      <button
                        type="button"
                        className={s.turnVoiceBtn}
                        onClick={() => voiceOutput.speak(turn.id, turn.text)}
                        aria-label={t("voice.listen")}
                      >
                        <Volume2 size={13} aria-hidden="true" />
                        <span>{t("voice.listen")}</span>
                      </button>
                    )}
                  </div>
                ) : null}

                {turn.cards?.map((card, index) => (
                  <div key={`${turn.id}-card-${index}`} className={s.cardZone}>
                    {card.kind === "dishes" ? <DishResults results={card.results} /> : null}
                    {card.kind === "branches" ? (
                      <BranchResults
                        branches={card.branches}
                        onOpenMenu={(branch) => void openMenu(branch)}
                      />
                    ) : null}
                    {card.kind === "menu" ? (
                      <MenuCard
                        branch={card.branch}
                        menus={card.menus}
                        hours={card.hours}
                        onAdd={(line) => (cart.add(line).ok ? "ok" : "blocked")}
                      />
                    ) : null}
                    {card.kind === "cart" ? (
                      <CartCard
                        onCheckout={() =>
                          void send(
                            locale === "en"
                              ? "get the total and checkout"
                              : "احسب الإجمالي وأكمل الطلب",
                          )
                        }
                      />
                    ) : null}
                    {card.kind === "quote" ? (
                      <QuoteCard
                        quote={card.quote}
                        busy={quoteBusy}
                        onConfirm={() => void confirmOrder(card.quote.total)}
                      />
                    ) : null}
                    {card.kind === "orders" ? (
                      <OrderCards orders={card.orders} onCancel={cancelOrder} />
                    ) : null}
                  </div>
                ))}

                {turn.chips?.length ? (
                  <div className={s.chipRow}>
                    {turn.chips.map((chip) => (
                      <button
                        key={chip.label}
                        type="button"
                        className={s.chip}
                        onClick={() => onChip(chip)}
                      >
                        {chip.label}
                      </button>
                    ))}
                  </div>
                ) : null}
              </div>
            </article>
          ))}

          {busy ? (
            <div className={`${s.turn} ${s.turnAssistant}`} aria-label={t("thread.thinking")}>
              <span className={s.assistantMark} aria-hidden="true">
                <Sparkles size={15} />
              </span>
              <div className={s.typing} aria-hidden="true">
                <span />
                <span />
                <span />
              </div>
            </div>
          ) : null}
          <div ref={endRef} />
        </section>

        <div className={s.composerDock}>
        <div className={s.voiceActions}>
          {voiceOutput.supported ? (
            <button
              type="button"
              className={s.turnVoiceBtn}
              aria-pressed={autoSpeak}
              onClick={() => setAutoSpeak((value) => !value)}
              aria-label={autoSpeak ? t("voice.autoOff") : t("voice.autoOn")}
            >
              {autoSpeak ? (
                <Volume2 size={13} aria-hidden="true" />
              ) : (
                <VolumeX size={13} aria-hidden="true" />
              )}
              <span>{autoSpeak ? t("voice.autoOff") : t("voice.autoOn")}</span>
            </button>
          ) : null}

          {voiceInput.supported ? (
            <div className={s.mic}>
              {voiceInput.listening ? (
                <>
                  <button
                    type="button"
                    className={`${s.turnVoiceBtn} ${s.micActive}`}
                    onClick={() => voiceInput.stop()}
                    aria-label={t("voice.stopRecord")}
                  >
                    <Square size={13} aria-hidden="true" />
                    <span>{t("voice.stopRecord")}</span>
                  </button>
                  <button
                    type="button"
                    className={s.turnVoiceBtn}
                    onClick={() => voiceInput.cancel()}
                    aria-label={t("voice.cancel")}
                  >
                    <X size={13} aria-hidden="true" />
                    <span>{t("voice.cancel")}</span>
                  </button>
                </>
              ) : (
                <button
                  type="button"
                  className={s.turnVoiceBtn}
                  disabled={busy}
                  onClick={() => voiceInput.start()}
                  aria-label={t("voice.record")}
                >
                  <Mic size={14} aria-hidden="true" />
                  <span>{voiceInput.interim ? voiceInput.interim : t("voice.record")}</span>
                </button>
              )}
            </div>
          ) : null}
        </div>

        {voiceOutput.error ? (
          <p className={s.voiceError} role="alert">
            {t("voice.outputError")}
          </p>
        ) : null}
        {voiceInput.error ? (
          <p className={s.voiceError} role="alert">
            {voiceInput.error}
          </p>
        ) : null}
        {voiceInput.interim ? (
          <p className={s.voiceOrientation}>{t("voice.listening")}</p>
        ) : null}

        <form
          className={s.composer}
          onSubmit={(event) => {
            event.preventDefault();
            void send(input);
          }}
        >
          <label htmlFor="conversation-input" className="sr-only">
            {t("composer.label")}
          </label>
          <textarea
            id="conversation-input"
            ref={composerRef}
            className={s.input}
            value={input}
            onChange={(event) => setInput(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                void send(input);
              }
            }}
            rows={1}
            placeholder={t("composer.placeholder")}
          />

          <button
            type="submit"
            className={s.send}
            disabled={busy || input.trim().length === 0}
            aria-label={t("composer.send")}
          >
            <ArrowUp size={18} aria-hidden="true" />
          </button>
        </form>
        <p className={s.composerFine}>{t("composer.hint")}</p>
        </div>
      </div>

      {locationOpen ? (
        <div className={s.sheetBackdrop} role="presentation" onClick={() => setLocationOpen(false)}>
          <div
            className={s.sheet}
            role="dialog"
            aria-modal="true"
            aria-labelledby="location-title"
            ref={sheetRef}
            tabIndex={-1}
            onClick={(event) => event.stopPropagation()}
          >
            <h2 id="location-title" className={s.sheetTitle}>
              {t("sheet.title")}
            </h2>
            <p className={s.sheetBody}>{t("sheet.body")}</p>
            {geoError ? (
              <p className={s.sheetError} role="alert">
                {geoError}
              </p>
            ) : null}
            <div className={s.sheetActions}>
              <Button onClick={setLocation}>
                <LocateFixed size={15} aria-hidden="true" /> {t("sheet.use")}
              </Button>
              <Button variant="ghost" onClick={() => setLocationOpen(false)}>
                {t("sheet.close")}
              </Button>
            </div>
            {cart.location ? (
              <button
                type="button"
                className={s.sheetClear}
                onClick={() => {
                  cart.clearLocation();
                  setLocationOpen(false);
                }}
              >
                {t("sheet.remove")}
              </button>
            ) : null}
          </div>
        </div>
      ) : null}

      {needsProfile && session.user ? (
        <WelcomeProfile
          user={session.user}
          locale={locale}
          onSaved={() => { setWelcomeCompleted(true); void session.refresh(); }}
          onLogout={() => void logout()}
        />
      ) : null}
    </div>
  );
}
