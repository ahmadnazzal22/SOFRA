"use client";

import { useCallback, useState, useSyncExternalStore } from "react";
import {
  BadgePercent,
  Bike,
  Coins,
  Loader2,
  Plus,
  RefreshCw,
  Store,
} from "lucide-react";

import { requestJson } from "@/app/lib/api";
import s from "./pricing-console.module.css";

type Tab = "promotions" | "delivery" | "loyalty";

type Promotion = {
  id: string;
  name: string;
  promotion_type: string;
  applies_to: string;
  code: string | null;
  percent_off: string | null;
  amount_off: string | null;
  funding_source: "SOFRA" | "Restaurant" | "Shared" | null;
  sofra_funding_percent: string | null;
  restaurant_funding_percent: string | null;
  min_order_subtotal: string;
  status: string;
  stackable: boolean;
  starts_at: string | null;
  ends_at: string | null;
};

type Policy = {
  id: string;
  name: string;
  currency: string;
  base_fee: string;
  included_distance_m: number;
  per_km_fee: string;
  min_fee: string;
  max_fee: string | null;
  free_delivery_threshold: string | null;
  fuel_reference_price_per_litre: string | null;
  fuel_surcharge_per_km: string | null;
  fuel_surcharge_cap: string | null;
  status: string;
  version: number;
};

type FundingSource = "" | "SOFRA" | "Restaurant" | "Shared";

type LoyaltySettings = {
  points_per_currency_unit: string;
  redemption_value_per_point: string;
  max_redeem_percent: string;
  min_redeem_points: number;
  points_expiry_days: number;
  referral_reward_points: number;
  referred_bonus_points: number;
  is_active: boolean;
};

function message(error: unknown): string {
  return error instanceof Error ? error.message : "تعذّر تنفيذ الطلب.";
}

function money(value: string | null, currency = "JOD"): string {
  if (value === null || value === undefined) return "—";
  return `${value} ${currency}`;
}

function isDeliveryPromotionType(type: string): boolean {
  return (
    type === "free_delivery" ||
    type === "delivery_percent" ||
    type === "delivery_fixed"
  );
}

function fundingLabel(promotion: Promotion): string | null {
  if (!isDeliveryPromotionType(promotion.promotion_type)) return null;
  if (
    !promotion.funding_source ||
    promotion.sofra_funding_percent === null ||
    promotion.restaurant_funding_percent === null
  ) {
    return "التمويل غير محدد (عرض قديم — مرفوض عند التفعيل أو الاستخدام)";
  }
  const sofra = `${promotion.sofra_funding_percent}٪`;
  const restaurant = `${promotion.restaurant_funding_percent}٪`;
  if (promotion.funding_source === "Shared") {
    return `التمويل: مشترك · SOFRA ${sofra} · المطعم ${restaurant}`;
  }
  if (promotion.funding_source === "SOFRA") {
    return `التمويل: SOFRA ${sofra}`;
  }
  return `التمويل: المطعم ${restaurant}`;
}

function fundingPercentages(
  source: FundingSource,
  sofra: string,
  restaurant: string,
): { sofra: number; restaurant: number } {
  if (source === "SOFRA") return { sofra: 100, restaurant: 0 };
  if (source === "Restaurant") return { sofra: 0, restaurant: 100 };
  if (source !== "Shared" || !sofra.trim() || !restaurant.trim()) {
    throw new Error("أدخل نسب التمويل المشتركة صراحةً.");
  }
  const sofraValue = Number(sofra);
  const restaurantValue = Number(restaurant);
  if (
    !Number.isFinite(sofraValue) ||
    !Number.isFinite(restaurantValue) ||
    sofraValue <= 0 ||
    restaurantValue <= 0 ||
    sofraValue > 100 ||
    restaurantValue > 100 ||
    sofraValue + restaurantValue !== 100
  ) {
    throw new Error("يجب أن تكون النسبتان موجبتين ومجموعهما 100 بالضبط.");
  }
  return { sofra: sofraValue, restaurant: restaurantValue };
}

const STORE_ID_STORAGE_KEY = "sofra.pricingStoreId";
const STORE_ID_CHANGE_EVENT = "sofra:pricing-store-id";

function subscribeToStoreId(onChange: () => void): () => void {
  window.addEventListener("storage", onChange);
  window.addEventListener(STORE_ID_CHANGE_EVENT, onChange);
  return () => {
    window.removeEventListener("storage", onChange);
    window.removeEventListener(STORE_ID_CHANGE_EVENT, onChange);
  };
}

function readStoreId(): string {
  return window.localStorage.getItem(STORE_ID_STORAGE_KEY) ?? "";
}

function readServerStoreId(): string {
  return "";
}

export default function PricingConsole() {
  const savedStoreId = useSyncExternalStore(
    subscribeToStoreId,
    readStoreId,
    readServerStoreId,
  );
  const [draftStoreId, setDraftStoreId] = useState<string | null>(null);
  const storeId = draftStoreId ?? savedStoreId;
  const [tab, setTab] = useState<Tab>("promotions");
  const [promotionType, setPromotionType] = useState("percent");
  const [fundingSource, setFundingSource] = useState<FundingSource>("");
  const [sofraPercent, setSofraPercent] = useState("");
  const [restaurantPercent, setRestaurantPercent] = useState("");
  const [promotions, setPromotions] = useState<Promotion[]>([]);
  const [policies, setPolicies] = useState<Policy[]>([]);
  const [settings, setSettings] = useState<LoyaltySettings | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const deliveryFundingRequired = isDeliveryPromotionType(promotionType);
  let fundingPreview: string | null = null;
  if (deliveryFundingRequired && fundingSource) {
    try {
      const split = fundingPercentages(
        fundingSource,
        sofraPercent,
        restaurantPercent,
      );
      fundingPreview = `SOFRA ${split.sofra}% · المطعم ${split.restaurant}%`;
    } catch {
      fundingPreview = "النسب غير مكتملة أو مجموعها ليس 100.";
    }
  }

  const load = useCallback(
    async (target: Tab, store: string) => {
      if (!store.trim()) {
        setError("أدخل معرّف المتجر أولاً.");
        return;
      }
      setBusy(true);
      setError(null);
      try {
        window.localStorage.setItem(STORE_ID_STORAGE_KEY, store.trim());
        window.dispatchEvent(new Event(STORE_ID_CHANGE_EVENT));
        if (target === "promotions") {
          setPromotions(
            await requestJson<Promotion[]>(
              `/api/console/stores/${encodeURIComponent(store.trim())}/promotions`,
            ),
          );
        } else if (target === "delivery") {
          setPolicies(
            await requestJson<Policy[]>(
              `/api/console/stores/${encodeURIComponent(store.trim())}/delivery-policies`,
            ),
          );
        } else {
          setSettings(
            await requestJson<LoyaltySettings>("/api/console/admin/loyalty/settings"),
          );
        }
      } catch (caught) {
        setError(message(caught));
      } finally {
        setBusy(false);
      }
    },
    [],
  );

  async function createPromotion(form: FormData) {
    const promotionType = String(form.get("promotion_type") ?? "percent");
    const appliesTo = promotionType.startsWith("delivery") ? "delivery" : "order";
    const value = String(form.get("value") ?? "").trim();
    const body: Record<string, unknown> = {
      name: String(form.get("name") ?? "").trim(),
      promotion_type: promotionType,
      applies_to: appliesTo,
      status: "draft",
      stackable: form.get("stackable") === "on",
      min_order_subtotal: String(form.get("min_order_subtotal") ?? "0") || "0",
    };
    const code = String(form.get("code") ?? "").trim();
    if (code) body.code = code;
    if (promotionType.endsWith("percent") && value) body.percent_off = value;
    if (promotionType.endsWith("fixed") && value) body.amount_off = value;
    const maxDiscount = String(form.get("max_discount_amount") ?? "").trim();
    if (maxDiscount) body.max_discount_amount = maxDiscount;
    if (isDeliveryPromotionType(promotionType)) {
      const source = String(form.get("funding_source") ?? "") as FundingSource;
      if (!source) {
        setError("اختر جهة تمويل خصم التوصيل قبل إنشاء العرض.");
        return;
      }
      const split = fundingPercentages(
        source,
        String(form.get("sofra_funding_percent") ?? ""),
        String(form.get("restaurant_funding_percent") ?? ""),
      );
      body.funding_source = source;
      body.sofra_funding_percent = split.sofra.toFixed(2);
      body.restaurant_funding_percent = split.restaurant.toFixed(2);
    }

    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await requestJson<Promotion>(
        `/api/console/stores/${encodeURIComponent(storeId.trim())}/promotions`,
        { method: "POST", body: JSON.stringify(body) },
      );
      setNotice("أُنشئ العرض كمسودة. فعّله من القائمة بعد المراجعة.");
      await load("promotions", storeId);
    } catch (caught) {
      setError(message(caught));
    } finally {
      setBusy(false);
    }
  }

  async function createPolicy(form: FormData) {
    const body: Record<string, unknown> = {
      name: String(form.get("name") ?? "").trim(),
      base_fee: String(form.get("base_fee") ?? "0"),
      included_distance_m: Number(form.get("included_distance_m") ?? 0),
      per_km_fee: String(form.get("per_km_fee") ?? "0"),
      min_fee: String(form.get("min_fee") ?? "0"),
      activate: true,
    };
    for (const [field, key] of [
      ["max_fee", "max_fee"],
      ["free_delivery_threshold", "free_delivery_threshold"],
      ["fuel_reference_price_per_litre", "fuel_reference_price_per_litre"],
      ["fuel_surcharge_per_km", "fuel_surcharge_per_km"],
      ["fuel_surcharge_cap", "fuel_surcharge_cap"],
    ] as const) {
      const value = String(form.get(field) ?? "").trim();
      if (value) body[key] = value;
    }

    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await requestJson<Policy>(
        `/api/console/stores/${encodeURIComponent(storeId.trim())}/delivery-policies`,
        { method: "POST", body: JSON.stringify(body) },
      );
      setNotice("أُضيفت سياسة التسعير وفُعّلت لهذا المتجر.");
      await load("delivery", storeId);
    } catch (caught) {
      setError(message(caught));
    } finally {
      setBusy(false);
    }
  }

  async function togglePromotion(promotion: Promotion) {
    setBusy(true);
    setError(null);
    try {
      await requestJson<Promotion>(
        `/api/console/promotions/${encodeURIComponent(promotion.id)}/status`,
        {
          method: "POST",
          body: JSON.stringify({
            status:
              promotion.status === "active" || promotion.status === "scheduled"
                ? "paused"
                : "active",
          }),
        },
      );
      await load("promotions", storeId);
    } catch (caught) {
      setError(message(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className={s.page} dir="rtl">
      <header className={s.header}>
        <div>
          <p className={s.eyebrow}>لوحة الشركاء</p>
          <h1>العروض والتوصيل والولاء</h1>
          <p className={s.muted}>
            كل الخصومات والرسوم تُحسب على الخادم وتُحفظ لقطةً مع الطلب. الأسعار هنا
            بالدينار الأردني بثلاث خانات عشرية.
          </p>
        </div>
        <a className={s.back} href="/manage">
          العودة إلى الإدارة
        </a>
      </header>

      <section className={s.storeBar}>
        <label className={s.storeField}>
          <Store size={17} aria-hidden="true" />
          <span>معرّف المتجر</span>
          <input
            value={storeId}
            onChange={(event) => setDraftStoreId(event.target.value)}
            placeholder="00000000-0000-0000-0000-000000000000"
            dir="ltr"
          />
        </label>
        <button
          className={s.button}
          onClick={() => void load(tab, storeId)}
          disabled={busy}
        >
          {busy ? <Loader2 className={s.spin} size={16} /> : <RefreshCw size={16} />}
          تحميل
        </button>
      </section>

      <nav className={s.tabs}>
        <button
          className={tab === "promotions" ? s.tabActive : s.tab}
          onClick={() => {
            setTab("promotions");
            void load("promotions", storeId);
          }}
        >
          <BadgePercent size={17} /> العروض
        </button>
        <button
          className={tab === "delivery" ? s.tabActive : s.tab}
          onClick={() => {
            setTab("delivery");
            void load("delivery", storeId);
          }}
        >
          <Bike size={17} /> تسعير التوصيل
        </button>
        <button
          className={tab === "loyalty" ? s.tabActive : s.tab}
          onClick={() => {
            setTab("loyalty");
            void load("loyalty", storeId);
          }}
        >
          <Coins size={17} /> الولاء
        </button>
      </nav>

      {error ? <p className={s.error}>{error}</p> : null}
      {notice ? <p className={s.notice}>{notice}</p> : null}

      {tab === "promotions" ? (
        <div className={s.grid}>
          <section className={s.panel}>
            <h2>العروض الحالية</h2>
            {promotions.length === 0 ? (
              <p className={s.muted}>لا توجد عروض بعد لهذا المتجر.</p>
            ) : (
              <ul className={s.list}>
                {promotions.map((promotion) => {
                  const funding = fundingLabel(promotion);
                  return (
                    <li key={promotion.id}>
                      <div>
                        <strong>{promotion.name}</strong>
                        <small>
                          {promotion.promotion_type} · {promotion.applies_to}
                          {promotion.code ? ` · ${promotion.code}` : ""}
                          {promotion.stackable ? "" : " · غير قابل للتراكم"}
                        </small>
                        {funding ? <small>{funding}</small> : null}
                      </div>
                      <div className={s.rowEnd}>
                        <span className={s.badge}>{promotion.status}</span>
                        <button
                          className={s.linkButton}
                          onClick={() => void togglePromotion(promotion)}
                          disabled={busy}
                        >
                          {promotion.status === "active" ||
                          promotion.status === "scheduled"
                            ? "إيقاف"
                            : "تفعيل"}
                        </button>
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>

          <section className={s.panel}>
            <h2>عرض جديد</h2>
            <form
              className={s.form}
              action={(form) => void createPromotion(form)}
            >
              <label>
                الاسم
                <input name="name" required maxLength={160} />
              </label>
              <label>
                النوع
                <select
                  name="promotion_type"
                  value={promotionType}
                  onChange={(event) => {
                    setPromotionType(event.target.value);
                    setFundingSource("");
                    setSofraPercent("");
                    setRestaurantPercent("");
                  }}
                >
                  <option value="percent">نسبة على الطلب</option>
                  <option value="fixed">مبلغ ثابت على الطلب</option>
                  <option value="free_delivery">توصيل مجاني</option>
                  <option value="delivery_percent">نسبة على التوصيل</option>
                  <option value="delivery_fixed">مبلغ على التوصيل</option>
                </select>
              </label>
              {deliveryFundingRequired ? (
                <>
                  <label>
                    جهة تمويل خصم التوصيل
                    <select
                      name="funding_source"
                      value={fundingSource}
                      onChange={(event) =>
                        setFundingSource(event.target.value as FundingSource)
                      }
                      required
                    >
                      <option value="">اختر الممول</option>
                      <option value="SOFRA">SOFRA — 100٪</option>
                      <option value="Restaurant">المطعم — 100٪</option>
                      <option value="Shared">مشاركة بنسب محددة</option>
                    </select>
                  </label>
                  {fundingSource === "Shared" ? (
                    <>
                      <label>
                        نسبة SOFRA
                        <input
                          name="sofra_funding_percent"
                          inputMode="decimal"
                          value={sofraPercent}
                          onChange={(event) => setSofraPercent(event.target.value)}
                          placeholder="50.00"
                          dir="ltr"
                          required
                        />
                      </label>
                      <label>
                        نسبة المطعم
                        <input
                          name="restaurant_funding_percent"
                          inputMode="decimal"
                          value={restaurantPercent}
                          onChange={(event) =>
                            setRestaurantPercent(event.target.value)
                          }
                          placeholder="50.00"
                          dir="ltr"
                          required
                        />
                      </label>
                    </>
                  ) : null}
                  <p className={s.muted}>
                    {fundingPreview
                      ? `التوزيع قبل الحفظ: ${fundingPreview}`
                      : "لا توجد جهة تمويل افتراضية؛ اختر الممول صراحةً."}
                  </p>
                </>
              ) : null}
              <label>
                القيمة (نسبة أو مبلغ)
                <input name="value" inputMode="decimal" placeholder="10" dir="ltr" />
              </label>
              <label>
                كود الخصم (اختياري)
                <input name="code" dir="ltr" maxLength={40} />
              </label>
              <label>
                الحد الأدنى للمجموع
                <input
                  name="min_order_subtotal"
                  inputMode="decimal"
                  defaultValue="0"
                  dir="ltr"
                />
              </label>
              <label>
                أقصى خصم (اختياري)
                <input name="max_discount_amount" inputMode="decimal" dir="ltr" />
              </label>
              <label className={s.check}>
                <input type="checkbox" name="stackable" defaultChecked />
                يتراكم مع العروض الأخرى
              </label>
              <button className={s.button} type="submit" disabled={busy}>
                <Plus size={16} /> إنشاء كمسودة
              </button>
            </form>
          </section>
        </div>
      ) : null}

      {tab === "delivery" ? (
        <div className={s.grid}>
          <section className={s.panel}>
            <h2>سياسات التسعير</h2>
            {policies.length === 0 ? (
              <p className={s.muted}>
                لا توجد سياسة لهذا المتجر. بدون سياسة يرفض الخادم تسعير التوصيل
                بدل تخمينه.
              </p>
            ) : (
              <ul className={s.list}>
                {policies.map((policy) => (
                  <li key={policy.id}>
                    <div>
                      <strong>{policy.name}</strong>
                      <small>
                        أساس {money(policy.base_fee, policy.currency)} · مشمول{" "}
                        {policy.included_distance_m} م · لكل كم{" "}
                        {money(policy.per_km_fee, policy.currency)}
                      </small>
                      <small>
                        حد أدنى {money(policy.min_fee, policy.currency)} · حد أعلى{" "}
                        {money(policy.max_fee, policy.currency)} · توصيل مجاني عند{" "}
                        {money(policy.free_delivery_threshold, policy.currency)}
                      </small>
                      {policy.fuel_surcharge_per_km ? (
                        <small>
                          وقود: مرجع{" "}
                          {money(
                            policy.fuel_reference_price_per_litre,
                            policy.currency,
                          )}{" "}
                          · لكل كم {money(policy.fuel_surcharge_per_km)} · سقف{" "}
                          {money(policy.fuel_surcharge_cap, policy.currency)}
                        </small>
                      ) : null}
                    </div>
                    <span className={s.badge}>{policy.status}</span>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className={s.panel}>
            <h2>سياسة جديدة</h2>
            <form className={s.form} action={(form) => void createPolicy(form)}>
              <label>
                الاسم
                <input name="name" required maxLength={160} />
              </label>
              <div className={s.inline}>
                <label>
                  رسوم الأساس
                  <input name="base_fee" inputMode="decimal" required dir="ltr" />
                </label>
                <label>
                  المسافة المشمولة (م)
                  <input
                    name="included_distance_m"
                    inputMode="numeric"
                    defaultValue="0"
                    dir="ltr"
                  />
                </label>
              </div>
              <div className={s.inline}>
                <label>
                  رسوم لكل كم
                  <input name="per_km_fee" inputMode="decimal" required dir="ltr" />
                </label>
                <label>
                  الحد الأدنى
                  <input name="min_fee" inputMode="decimal" defaultValue="0" dir="ltr" />
                </label>
              </div>
              <div className={s.inline}>
                <label>
                  الحد الأعلى (اختياري)
                  <input name="max_fee" inputMode="decimal" dir="ltr" />
                </label>
                <label>
                  توصيل مجاني عند (اختياري)
                  <input
                    name="free_delivery_threshold"
                    inputMode="decimal"
                    dir="ltr"
                  />
                </label>
              </div>
              <div className={s.inline}>
                <label>
                  سعر الوقود المرجعي (اختياري)
                  <input
                    name="fuel_reference_price_per_litre"
                    inputMode="decimal"
                    dir="ltr"
                  />
                </label>
                <label>
                  بدل وقود لكل كم (اختياري)
                  <input name="fuel_surcharge_per_km" inputMode="decimal" dir="ltr" />
                </label>
              </div>
              <label>
                سقف بدل الوقود (اختياري)
                <input name="fuel_surcharge_cap" inputMode="decimal" dir="ltr" />
              </label>
              <button className={s.button} type="submit" disabled={busy}>
                <Plus size={16} /> إضافة وتفعيل
              </button>
            </form>
          </section>
        </div>
      ) : null}

      {tab === "loyalty" ? (
        <section className={s.panel}>
          <h2>إعدادات برنامج الولاء</h2>
          {settings ? (
            <dl className={s.facts}>
              <div>
                <dt>نقاط الاكتساب لكل وحدة عملة</dt>
                <dd>{settings.points_per_currency_unit}</dd>
              </div>
              <div>
                <dt>قيمة النقطة عند الاستبدال</dt>
                <dd>{settings.redemption_value_per_point}</dd>
              </div>
              <div>
                <dt>أقصى نسبة من الطلب تُدفع بالنقاط</dt>
                <dd>{settings.max_redeem_percent}%</dd>
              </div>
              <div>
                <dt>أقل نقاط للاستبدال</dt>
                <dd>{settings.min_redeem_points}</dd>
              </div>
              <div>
                <dt>صلاحية النقاط (أيام)</dt>
                <dd>{settings.points_expiry_days || "بدون انتهاء"}</dd>
              </div>
              <div>
                <dt>مكافأة المُحيل / المُحال</dt>
                <dd>
                  {settings.referral_reward_points} / {settings.referred_bonus_points}
                </dd>
              </div>
              <div>
                <dt>الحالة</dt>
                <dd>{settings.is_active ? "مفعّل" : "موقوف"}</dd>
              </div>
            </dl>
          ) : (
            <p className={s.muted}>
              تُعرض إعدادات الولاء لحسابات إدارة سُفرة فقط؛ حسابات المتاجر ترى
              رصيدها وسجلها من التطبيق.
            </p>
          )}
        </section>
      ) : null}
    </main>
  );
}
