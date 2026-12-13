"use client";

import { fetchBranchMenu, fetchOpeningHours } from "./catalog";
import { describeRequest, normalizeArabic, parseRequest } from "./arabic-query";
import { splitBranchName } from "./clean";
import { priceFor } from "./format-locale";
import { interpretMessage, stripMenuWords } from "./conversation-intent";
import { fetchOrders, fetchQuote } from "./orders";
import type { Locale } from "./locale";
import type { CartLine } from "./cart";
import { searchRestaurants, searchCatalog as toolSearchCatalog } from "./tools";
import type {
  Branch,
  CustomerOrder,
  DeliveryLocation,
  OpeningHour,
  OrderQuote,
  PublicMenu,
  SearchResult,
} from "./types";

export type DishCardData = {
  kind: "dishes";
  results: SearchResult[];
  total: number;
  context: string | null;
};

export type Card =
  | DishCardData
  | { kind: "branches"; branches: Branch[] }
  | { kind: "menu"; branch: Branch; menus: PublicMenu[]; hours: OpeningHour[] }
  | { kind: "cart" }
  | { kind: "quote"; quote: OrderQuote }
  | { kind: "orders"; orders: CustomerOrder[] };

export type ChipAction = "location" | "send";

export type Chip = { label: string; action?: ChipAction; message?: string };

export type Reply = { text: string; cards?: Card[]; chips?: Chip[] };

export type ConversationContext = {
  location: DeliveryLocation | null;
  cart: {
    lines: CartLine[];
    count: number;
    subtotal: number;
    currency: string | null;
    branchId: string | null;
    branchName: string | null;
  };
};

function startChips(locale: Locale): Chip[] {
  return locale === "en"
    ? [
        { label: "A burger for two", message: "a burger for two" },
        { label: "Something nearby", message: "recommend a nearby restaurant" },
        { label: "Where is my order?", message: "where is my order?" },
      ]
    : [
        { label: "بدي برجر لشخصين", message: "بدي برجر لشخصين" },
        { label: "اقترح مطعماً قريباً", message: "اقترح مطعماً قريباً" },
        { label: "وين طلبي؟", message: "وين طلبي؟" },
      ];
}

function budgetChips(locale: Locale): Chip[] {
  return locale === "en"
    ? [
        { label: "Under 3 JOD", message: "a meal under 3" },
        { label: "Under 5 JOD", message: "a meal under 5" },
        { label: "Open restaurants", message: "recommend a nearby restaurant" },
      ]
    : [
        { label: "أقل من 3 د.أ", message: "وجبة بأقل من 3" },
        { label: "أقل من 5 د.أ", message: "وجبة بأقل من 5" },
        { label: "المطاعم المفتوحة", message: "اقترح مطعماً قريباً" },
      ];
}

function credit(message: string, locale: Locale): string {
  const parsed = parseRequest(message);
  const bits: string[] = [];
  if (parsed.people) bits.push(locale === "en" ? `for ${parsed.people}` : `لـ${parsed.people}`);
  if (parsed.maxPrice)
    bits.push(locale === "en" ? `under ${parsed.maxPrice} JOD` : `تحت ${parsed.maxPrice} د.أ`);
  return bits.length ? ` (${bits.join(" · ")})` : "";
}

/**
 * Brand names are needed to honour «بدي بيتزا من لا كاسا ايطاليانو»: the
 * catalog search is dish-only, so a named restaurant has to restrict its rows
 * instead of showing another restaurant's pizzas. The list is read once.
 */
let brandNamesPromise: Promise<string[]> | null = null;

function knownBrandNames(): Promise<string[]> {
  if (!brandNamesPromise) {
    brandNamesPromise = searchRestaurants({ limit: 50 })
      .then(({ results }) =>
        Array.from(new Set(results.map((row) => splitBranchName(row.name).brand))),
      )
      .catch(() => [] as string[]);
  }
  return brandNamesPromise;
}

function namedBrand(message: string, brands: string[]): string | null {
  const haystack = ` ${normalizeArabic(message)} `;
  return (
    brands
      .filter((brand) => normalizeArabic(brand).length > 2)
      .sort((a, b) => b.length - a.length)
      .find((brand) => haystack.includes(normalizeArabic(brand))) ?? null
  );
}

async function dishReply(
  message: string,
  ctx: ConversationContext,
  locale: Locale,
): Promise<Reply> {
  const en = locale === "en";
  const intent = interpretMessage(message);
  const context = describeRequest(parseRequest(message));
  const useNearby = intent.nearby && ctx.location;

  const response = await toolSearchCatalog({
    query: intent.query || null,
    browse: !intent.query,
    maxPrice: intent.maxPrice,
    latitude: useNearby ? ctx.location?.latitude : null,
    longitude: useNearby ? ctx.location?.longitude : null,
    limit: 12,
  });

  const brand = namedBrand(message, await knownBrandNames());
  const scoped = brand
    ? (response.results ?? []).filter((row) => row.brand_name === brand)
    : null;
  if (brand && scoped && scoped.length === 0) {
    // The named restaurant has no dish matching the request: open its menu
    // rather than answering with another restaurant's dishes.
    return menuReply(brand, locale);
  }
  const results = scoped ?? response.results ?? [];
  if (results.length === 0) {
    return {
      text: intent.query
        ? en
          ? `I found no “${intent.query}”${credit(message, locale)} in the published branch menus. Try a broader word, or raise your price ceiling.`
          : `ما لقيت هالصنف بالمنيو المتوفر عندي حاليًا، بس بقدر أدورلك على بديل قريب منه. جرّب كلمة أعمّ مثل «دجاج» أو «حلويات»، أو ارفع سقف السعر.`
        : en
          ? "No matches right now. Try a cuisine or raise the price ceiling."
          : "ما في نتائج مطابقة الآن. جرّب نوع أكل أو ارفع سقف السعر.",
      chips: budgetChips(locale),
    };
  }

  const cheapest = results.reduce(
    (min, row) => Math.min(min, Number(row.price)),
    Number.POSITIVE_INFINITY,
  );
  const branches = new Set(results.map((row) => row.branch_id)).size;
  const price = Number.isFinite(cheapest) ? cheapest.toFixed(2) : "—";

  return {
    text: en
      ? `Here ${results.length === 1 ? "is" : "are"} ${results.length} ${brand ? `${brand} ` : ""}dish${results.length === 1 ? "" : "es"}${credit(message, locale)} from ${branches} branch${branches === 1 ? "" : "es"}; the cheapest is ${price} JOD. Prices come from each branch menu and availability is what's published right now.`
      : brand
        ? `أكيد! هاي ${results.length} صنف من ${brand}${credit(message, locale)}، وأرخصها ${price} د.أ. الأسعار من قائمة الفرع، والتوفّر كما هو منشور الآن.`
        : `هاي ${results.length} صنف${credit(message, locale)} من ${branches} فرع، وأرخصها ${price} د.أ. الأسعار من قائمة كل فرع، والتوفّر كما هو منشور الآن.`,
    cards: [{ kind: "dishes", results, total: results.length, context }],
    chips: budgetChips(locale),
  };
}

async function branchReply(ctx: ConversationContext, locale: Locale): Promise<Reply> {
  const en = locale === "en";
  const { results } = await searchRestaurants({ limit: 12 });
  if (results.length === 0) {
    return {
      text: en
        ? "No branches are published yet. They will appear here as soon as a branch menu is published."
        : "ما في فروع منشورة بعد. أول ما تُنشر قائمة فرع رح تظهر هنا.",
      chips: startChips(locale),
    };
  }
  const open = results.filter((branch) => branch.test_service_status === "open").length;
  return {
    text: en
      ? `${results.length} published branches${open ? `, ${open} open now` : ""}. ${ctx.location ? "Open any branch to see its full menu." : "Set your location and I'll rank them by distance."}`
      : `${results.length} فرع منشور${open ? `، منها ${open} مفتوح الآن` : ""}. ${ctx.location ? "افتح أي فرع تشوف قائمته كاملة." : "حدّد موقعك وأرتّبها حسب الأقرب لك."}`,
    cards: [{ kind: "branches", branches: results }],
    chips: ctx.location
      ? [
          {
            label: en ? "Open restaurants" : "المطاعم المفتوحة",
            message: en ? "recommend a nearby restaurant" : "اقترح مطعماً قريباً",
          },
        ]
      : [
          { label: en ? "Set my location" : "حدّد موقعي", action: "location" },
          ...startChips(locale).slice(0, 2),
        ],
  };
}

async function menuReply(message: string, locale: Locale): Promise<Reply> {
  const en = locale === "en";
  const intent = interpretMessage(message);
  const query = stripMenuWords(intent.query) || stripMenuWords(message);
  const { results } = await searchRestaurants({ limit: 50 });

  if (!query) {
    if (results.length === 0) {
      return {
        text: en
          ? "No branches are published yet."
          : "ما في فروع منشورة بعد. أول ما تُنشر قائمة فرع رح تظهر هنا.",
        chips: startChips(locale),
      };
    }
    return {
      text: en
        ? "Which restaurant's menu do you want? Pick a published branch below."
        : "أي مطعم بدك تشوف قائمته؟ هاي الفروع المنشورة — اختر واحداً وتفتح قائمته.",
      cards: [{ kind: "branches", branches: results }],
      chips: startChips(locale),
    };
  }

  const needle = query.toLowerCase();
  const branch =
    results.find((row) => row.name.toLowerCase().includes(needle)) ??
    results.find((row) => splitBranchName(row.name).brand.toLowerCase().includes(needle));

  if (!branch) {
    return {
      text: en
        ? `I found no branch named “${query}”. Tell me the restaurant name, or ask for a dish and I'll show which branch serves it.`
        : `ما لقيت فرعاً باسم «${query}». قل لي اسم المطعم، أو اسأل عن طبق وأنا أدلّك على الفرع اللي يقدّمه.`,
      chips: [
        { label: en ? "Show all restaurants" : "اعرض كل المطاعم", message: en ? "recommend a nearby restaurant" : "اقترح مطعماً قريباً" },
      ],
    };
  }

  const [menus, hours] = await Promise.all([
    fetchBranchMenu(branch.id).catch(() => [] as PublicMenu[]),
    fetchOpeningHours(branch.id).catch(() => [] as OpeningHour[]),
  ]);

  if (menus.length === 0) {
    return {
      text: en
        ? `${splitBranchName(branch.name).brand}'s menu isn't available right now. Try again in a moment.`
        : `قائمة ${splitBranchName(branch.name).brand} ما وصلت الآن. جرّب بعد لحظات.`,
      chips: startChips(locale),
    };
  }

  const itemCount = menus.reduce(
    (sum, menu) =>
      sum + menu.categories.reduce((count, category) => count + category.items.length, 0),
    0,
  );
  const { brand, branch: branchLabel } = splitBranchName(branch.name);

  return {
    text: en
      ? `This is ${brand} — ${branchLabel}: ${itemCount} dishes. Add anything straight to your cart.`
      : `هاي قائمة ${brand} — ${branchLabel}، ${itemCount} صنفاً. اضغط أي صنف تشوف تفاصيله، وأضفه للسلة مباشرة.`,
    cards: [{ kind: "menu", branch, menus, hours }],
    chips: [
      { label: en ? "Where is my order?" : "وين طلبي؟", message: en ? "where is my order?" : "وين طلبي؟" },
    ],
  };
}

function cartReply(ctx: ConversationContext, locale: Locale): Reply {
  const en = locale === "en";
  if (ctx.cart.lines.length === 0) {
    return {
      text: en
        ? "Your cart is empty. Tell me what you crave and I'll pull dishes from the published menus."
        : "سلتك فاضية. قل لي شو تشتهي وأنا أجيب لك أطباقاً من القوائم المنشورة.",
      chips: startChips(locale),
    };
  }
  const branch = ctx.cart.branchName ?? (en ? "the branch" : "الفرع");
  return {
    text: en
      ? `Your cart from ${branch}: ${ctx.cart.count} item${ctx.cart.count === 1 ? "" : "s"}, roughly ${priceFor(ctx.cart.subtotal, ctx.cart.currency ?? "JOD", locale)}. The server calculates the final total with delivery.`
      : `سلتك من ${branch}: ${ctx.cart.count} صنف${ctx.cart.count === 1 ? "" : "اً"} بمجموع تقديري ${priceFor(ctx.cart.subtotal, ctx.cart.currency ?? "JOD", locale)}. المجموع النهائي يحسبه الخادم مع رسوم التوصيل.`,
    cards: [{ kind: "cart" }],
    chips: [
      {
        label: en ? "Get the total" : "احسب الإجمالي",
        message: en ? "get the total and checkout" : "احسب الإجمالي وأكمل الطلب",
      },
    ],
  };
}

async function checkoutReply(ctx: ConversationContext, locale: Locale): Promise<Reply> {
  const en = locale === "en";
  if (ctx.cart.lines.length === 0) {
    return {
      text: en
        ? "Add something to the cart first. Tell me what you want and I'll add it."
        : "قبل الحساب، لازم يكون في أصناف بالسلة. قل لي شو بدك وأنا أضيفه.",
      chips: startChips(locale),
    };
  }
  if (!ctx.location) {
    return {
      text: en
        ? "I still need your delivery location. Set it and the server will calculate distance and fees before confirmation."
        : "باقي موقع التوصيل. حدّده وأنا أحسب المسافة والرسوم على الخادم قبل التأكيد.",
      chips: [
        { label: en ? "Set my location" : "حدّد موقعي", action: "location" },
        { label: en ? "Back to cart" : "رجّعني للسلة", message: en ? "my cart" : "سلتي" },
      ],
    };
  }

  const branchId = ctx.cart.branchId;
  if (!branchId) {
    return {
      text: en
        ? "The cart isn't tied to a branch. Empty it and add from a single branch."
        : "السلة مو مرتبطة بفرع. أفرغها وأضف من فرع واحد.",
      chips: startChips(locale),
    };
  }

  try {
    const quote = await fetchQuote({
      branch_id: branchId,
      items: ctx.cart.lines.map((line) => ({
        item_id: line.itemId,
        quantity: line.quantity,
      })),
      delivery_address: ctx.location.label,
      latitude: ctx.location.latitude,
      longitude: ctx.location.longitude,
    });
    return {
      text: en
        ? `Your order total from ${ctx.cart.branchName ?? "the branch"}: ${priceFor(quote.total, quote.currency, locale)} including delivery. Review the lines and confirm whenever you're ready — this is a test order with no payment.`
        : `هذا إجمالي طلبك من ${ctx.cart.branchName ?? "الفرع"}: ${priceFor(quote.total, quote.currency, locale)} شامل رسوم التوصيل. راجع البنود وأكّد متى ما كنت جاهزاً — الطلب تجريبي وغير مدفوع.`,
      cards: [{ kind: "quote", quote }],
      chips: [{ label: en ? "Back to cart" : "رجّعني للسلة", message: en ? "my cart" : "سلتي" }],
    };
  } catch (error) {
    return {
      text:
        error instanceof Error ? error.message : en ? "Couldn't calculate the total." : "تعذّر حساب الإجمالي الآن. جرّب مرة ثانية.",
      chips: [{ label: en ? "Set my location" : "حدّد موقعي", action: "location" }],
    };
  }
}

function statusText(status: string, locale: Locale): string {
  const ar: Record<string, string> = {
    pending: "بانتظار قبول المطعم",
    accepted: "قبلها المطعم",
    preparing: "قيد التحضير",
    ready: "جاهز",
    out_for_delivery: "في الطريق إليك",
    delivered: "تم التسليم",
    rejected: "مرفوض",
    cancelled: "ملغى",
  };
  const en: Record<string, string> = {
    pending: "waiting for the restaurant to accept",
    accepted: "accepted by the restaurant",
    preparing: "being prepared",
    ready: "ready",
    out_for_delivery: "on the way to you",
    delivered: "delivered",
    rejected: "rejected",
    cancelled: "cancelled",
  };
  const map = locale === "en" ? en : ar;
  return map[status] ?? status;
}

async function trackReply(message: string, locale: Locale): Promise<Reply> {
  const en = locale === "en";
  const intent = interpretMessage(message);
  try {
    const orders = await fetchOrders(10);
    if (intent.orderId) {
      const match = orders.find((order) => order.id === intent.orderId);
      if (match) {
        return {
          text: en
            ? `Your order is currently ${statusText(match.status, locale)}.`
            : `حالة طلبك الآن: ${statusText(match.status, locale)}.`,
          cards: [{ kind: "orders", orders: [match] }],
          chips: [{ label: en ? "All my orders" : "اعرض كل الطلبات", message: en ? "my orders" : "طلباتي" }],
        };
      }
    }
    if (orders.length === 0) {
      return {
        text: en
          ? "You have no orders yet. The first one you confirm will appear here with its status."
          : "ما في طلبات على حسابك بعد. أول طلب بتأكّده رح يظهر هنا مع حالته.",
        chips: startChips(locale),
      };
    }
    const latest = orders[0];
    return {
      text: en
        ? `Your latest order is ${statusText(latest.status, locale)}. Details are below, and you can request cancellation when the status allows it.`
        : `آخر طلب لك حالته: ${statusText(latest.status, locale)}. التفاصيل تحت، وتقدر تطلب إلغاء إذا كانت حالة الطلب تسمح.`,
      cards: [{ kind: "orders", orders: orders.slice(0, 3) }],
      chips: [
        { label: en ? "I want food" : "بدي آكل شي", message: en ? "recommend a nearby restaurant" : "اقترح مطعماً قريباً" },
      ],
    };
  } catch (error) {
    return {
      text:
        error instanceof Error ? error.message : en ? "Couldn't load your orders." : "تعذّر جلب طلباتك الآن.",
      chips: startChips(locale),
    };
  }
}

export async function respond(
  message: string,
  ctx: ConversationContext,
  locale: Locale = "ar",
): Promise<Reply> {
  const en = locale === "en";
  const intent = interpretMessage(message);

  switch (intent.action) {
    case "medical":
      return {
        text: en
          ? "I'm a food and ordering assistant only, and I can't give a diagnosis, dose, or drug advice. If this is a health issue or worry, please contact a doctor, a pharmacist, or an emergency service."
          : "أنا مساعد طعام وطلبات بس، وما بقدر أعطي تشخيص أو جرعات أو نصائح دوائية. إذا الموضوع صحي أو فيه أعراض مقلقة، الأفضل ترجع لدكتور أو صيدلي أو جهة طوارئ.",
      };
    case "greet":
      return {
        text: en
          ? "Hey! Tell me what you feel like eating — a dish, a budget, or “where is my order?” — and I'll search the published branch menus."
          : "هلا والله! قولي شو نفسك تاكل — صنف، ميزانية، أو «وين طلبي» — وأنا بدورلك بقوائم الفروع المنشورة.",
        chips: startChips(locale),
      };
    case "thanks":
      return {
        text: en
          ? "Anytime! If you want another dish or want to check your order, just say so."
          : "العفو، دوماً بخدمتك! إذا بدك صنف ثاني أو تطمن على طلبك، أنا موجود.",
        chips: startChips(locale),
      };
    case "order":
      return {
        text: en
          ? "Sure — what would you like to order? Name a dish or a restaurant and I'll show the real options."
          : "أكيد! شو بدك تطلب؟ سمّي الصنف أو المطعم وأنا بعرضلك الخيارات الحقيقية.",
        chips: startChips(locale),
      };
    case "complain":
      return {
        text: en
          ? "I'm sorry about that. I can check the real status of your order now — nothing changes until the restaurant or the server updates it."
          : "بعتذر منك عن هالإزعاج. بقدر أطمنك على حالة طلبك الحقيقية هلأ — وما بغيّر أي شي إلا لما المطعم أو النظام يحدّثها.",
        chips: [
          { label: en ? "Where is my order?" : "وين طلبي؟", message: en ? "where is my order?" : "وين طلبي؟" },
        ],
      };
    case "help":
      return {
        text: en
          ? "I search branch dishes and prices, open any restaurant's menu, fill your cart, get the server-calculated total, confirm a test order, and follow its status. Every result comes from published branch data — I never invent prices."
          : "أقدر أبحث في أصناف الفروع وأسعارها، أفتح لك قائمة أي مطعم، أضيف للسلة، أحسب الإجمالي على الخادم، أؤكد طلباً تجريبياً، وأتابع حالة طلبك. كل نتيجة تجي من بيانات الفرع المنشورة، ولا أصنع أسعاراً.",
        chips: startChips(locale),
      };
    case "browse":
      return branchReply(ctx, locale);
    case "menu":
      return menuReply(message, locale);
    case "cart":
      return cartReply(ctx, locale);
    case "checkout":
      return checkoutReply(ctx, locale);
    case "track":
      return trackReply(message, locale);
    case "cancel":
      return {
        text: en
          ? "Cancellation starts from the order card: ask “where is my order?” and choose a reason. The server checks the status first, so I won't promise a cancellation that isn't allowed."
          : "إلغاء الطلب يتم من بطاقة الطلب نفسها: افتح «وين طلبي؟» واختر سبب الإلغاء. الخادم يتحقق من حالة الطلب قبل القبول، فلا أوعد بإلغاء غير مسموح.",
        chips: [{ label: en ? "Where is my order?" : "وين طلبي؟", message: en ? "where is my order?" : "وين طلبي؟" }],
      };
    case "search":
      return dishReply(message, ctx, locale);
    default:
      return {
        text: en
          ? "I didn't quite get that. Try “a burger for two”, “under 5”, “menu for Burger Makers”, or “where is my order?”."
          : "ما فهمت عليك تماماً. جرّب مثلاً: «بدي برجر لشخصين»، «معي 5 ليرات»، «قائمة برجر ميكرز»، أو «وين طلبي؟».",
        chips: startChips(locale),
      };
  }
}
