/** Small JSON client for the first-party BFF routes. */

import { currentLocale } from "./locale";
import {
  ADMIN_MFA_NOT_CONFIGURED,
  ADMIN_MFA_REQUIRED,
  MFA_TEMPORARILY_UNAVAILABLE,
  MFA_VERIFICATION_FAILED,
} from "./mfa-challenge";

export class ApiError extends Error {
  readonly status: number;
  readonly issues: { field: string; message: string }[];

  constructor(message: string, status: number, issues: { field: string; message: string }[] = []) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.issues = issues;
  }

  /** True when the request never reached the server. */
  get isNetworkError(): boolean {
    return this.status === 0;
  }
}

type Localized = { ar: string; en: string };

export async function requestJson<T>(
  path: string,
  init?: RequestInit,
): Promise<T> {
  const headers = new Headers(init?.headers);
  if (init?.body && !headers.has("content-type")) {
    headers.set("content-type", "application/json");
  }

  let response: Response;
  try {
    response = await fetch(path, {
      ...init,
      headers,
      cache: "no-store",
      // Same-origin cookie auth: credentials must be included so the browser
      // sends stored cookies on requests and stores Set-Cookie from login.
      credentials: init?.credentials ?? "include",
    });
  } catch {
    // fetch rejects on network failure, where there is no HTTP status to read.
    throw new ApiError(localized(NETWORK_ERRORS), 0);
  }

  if (response.status === 204) return undefined as T;

  let payload: unknown;
  try {
    payload = await response.json();
  } catch {
    throw new ApiError(localized(INVALID_RESPONSE_ERRORS), response.status);
  }

  if (!response.ok) {
    throw new ApiError(describeError(payload, response.status), response.status);
  }
  return payload as T;
}

const NETWORK_ERRORS: Localized = {
  ar: "تعذّر الاتصال بالخدمة. تحقّق من اتصالك وجرّب مرة أخرى.",
  en: "Couldn't reach the service. Check your connection and try again.",
};

const INVALID_RESPONSE_ERRORS: Localized = {
  ar: "تعذّر قراءة استجابة الخدمة. حاول مرة أخرى.",
  en: "Couldn't read the service response. Try again.",
};

const GENERIC_ERRORS: Localized = {
  ar: "لم تكتمل العملية. حاول مرة أخرى.",
  en: "The request didn't complete. Try again.",
};

/** Backend details stay in English; these are the ones a customer can hit. */
const ERROR_MESSAGES: Record<string, Localized> = {
  "Authentication required.": {
    ar: "يلزم تسجيل الدخول للمتابعة.",
    en: "Authentication required.",
  },
  "Your session has expired. Sign in again.": {
    ar: "انتهت صلاحية جلستك. سجّل الدخول من جديد.",
    en: "Your session has expired. Sign in again.",
  },
  "Invalid phone number or password.": {
    ar: "رقم الهاتف أو كلمة المرور غير صحيحة.",
    en: "Invalid phone number or password.",
  },
  "Too many attempts. Please try again later.": {
    ar: "محاولات كثيرة. جرّب بعد قليل.",
    en: "Too many attempts. Please try again later.",
  },
  "Please try again later.": {
    ar: "محاولات كثيرة. جرّب بعد قليل.",
    en: "Too many attempts. Please try again later.",
  },
  "Invalid request origin.": {
    ar: "طلب غير صالح.",
    en: "Invalid request origin.",
  },
  "Invalid JSON body.": {
    ar: "تعذّر قراءة الطلب. حاول مرة أخرى.",
    en: "The request body couldn't be read. Try again.",
  },
  "SOFRA service is unavailable.": {
    ar: "خدمة سُفرة غير متاحة الآن.",
    en: "SOFRA service is unavailable.",
  },
  "Invalid response from the service.": {
    ar: "وصلت استجابة غير مفهومة من الخدمة. حاول مرة أخرى.",
    en: "The service sent an unreadable response. Try again.",
  },
  "Authentication service is unavailable. Try signing out again.": {
    ar: "خدمة الحساب غير متاحة الآن. حاول تسجيل الخروج مرة أخرى.",
    en: "The account service is unavailable. Try signing out again.",
  },
  "Insufficient permissions.": {
    ar: "لا تملك صلاحية لهذا الإجراء.",
    en: "Insufficient permissions.",
  },
  "Insufficient finance permissions.": {
    ar: "لا تملك صلاحية مالية لهذا الإجراء.",
    en: "Insufficient finance permissions.",
  },
  [MFA_VERIFICATION_FAILED]: {
    ar: "رمز التحقق غير صالح أو انتهت صلاحيته. سجّل الدخول من جديد للحصول على رمز جديد.",
    en: "The verification code is invalid or has expired. Sign in again to get a new code.",
  },
  [MFA_TEMPORARILY_UNAVAILABLE]: {
    ar: "التحقق متعدد العوامل غير متاح حالياً. حاول مرة أخرى لاحقاً.",
    en: "MFA verification is temporarily unavailable. Try again later.",
  },
  [ADMIN_MFA_REQUIRED]: {
    ar: "هذا الإجراء يتطلب تحققاً إدارياً متعدد العوامل.",
    en: "Administrative MFA is required for this action.",
  },
  [ADMIN_MFA_NOT_CONFIGURED]: {
    ar: "التحقق الإداري متعدد العوامل غير مفعّل في هذه البيئة.",
    en: "Administrative MFA is not configured in this environment.",
  },
  "One or more permissions are unavailable.": {
    ar: "واحدة أو أكثر من الصلاحيات غير متاحة.",
    en: "One or more permissions are unavailable.",
  },
  "One or more permissions cannot be assigned to store roles.": {
    ar: "لا يمكن منح واحدة أو أكثر من هذه الصلاحيات لأدوار المتاجر.",
    en: "One or more permissions cannot be assigned to store roles.",
  },
  "Unsupported request path.": {
    ar: "المسار المطلوب غير مدعوم.",
    en: "The requested path is not supported.",
  },
  "Unsupported query parameter.": {
    ar: "أحد معاملات الطلب غير مدعوم.",
    en: "An unsupported query parameter was sent.",
  },
  "Request body is too large.": {
    ar: "حجم الطلب كبير جداً.",
    en: "The request body is too large.",
  },
  "This order can no longer be cancelled.": {
    ar: "لم يعد يمكن إلغاء هذا الطلب.",
    en: "This order can no longer be cancelled.",
  },
  "A cancellation request is already awaiting a decision.": {
    ar: "يوجد طلب إلغاء بانتظار القرار بالفعل.",
    en: "A cancellation request is already awaiting a decision.",
  },
  "Resolve the pending cancellation request before changing order status.": {
    ar: "بتّ طلب الإلغاء المعلّق قبل تغيير حالة الطلب.",
    en: "Resolve the pending cancellation request before changing order status.",
  },
  "No phone verification provider is configured.": {
    ar: "التحقق عبر الهاتف غير مفعّل في هذه البيئة.",
    en: "Phone verification is not enabled in this environment.",
  },
  "Phone verification failed.": {
    ar: "تعذّر التحقق من رقم الهاتف.",
    en: "Phone verification failed.",
  },
  "Verification code has expired.": {
    ar: "انتهت صلاحية الرمز. أعد إرساله من جديد.",
    en: "The code has expired. Request a new one.",
  },
  // Validation keys produced by the BFF for its own 400/422 responses.
  "Phone number and password are required.": {
    ar: "رقم الهاتف وكلمة المرور مطلوبان.",
    en: "Phone number and password are required.",
  },
  "Phone number is required.": {
    ar: "رقم الهاتف مطلوب.",
    en: "Phone number is required.",
  },
  "Enter the 6-digit verification code.": {
    ar: "أدخل الرمز المكوّن من 6 أرقام.",
    en: "Enter the 6-digit verification code.",
  },
  "Challenge and verification code are required.": {
    ar: "جلسة التحقق والرمز مطلوبان.",
    en: "The challenge and verification code are required.",
  },
};

// --- FastAPI validation errors (422) ----------------------------------------

const FIELD_LABELS: Record<string, Localized> = {
  phone: { ar: "رقم الهاتف", en: "Phone number" },
  password: { ar: "كلمة المرور", en: "Password" },
  code: { ar: "رمز التحقق", en: "Verification code" },
  challenge_token: { ar: "جلسة التحقق", en: "Verification session" },
  refresh_token: { ar: "جلسة التجديد", en: "Refresh session" },
};

const FIELD_MESSAGES = {
  missing: {
    ar: "هذا الحقل مطلوب.",
    en: "This field is required.",
  },
  phone: {
    ar: "أدخل رقم هاتف صحيحاً بالصيغة الدولية، مثل +9627XXXXXXXX.",
    en: "Enter a valid phone number in international format, e.g. +9627XXXXXXXX.",
  },
  password: {
    ar: "استخدم 12 حرفاً على الأقل لكلمة المرور.",
    en: "Use at least 12 characters for the password.",
  },
  code: {
    ar: "أدخل الرمز المكوّن من 6 أرقام.",
    en: "Enter the 6-digit code.",
  },
} as const;

const MAX_REPORTED_ISSUES = 3;

/**
 * Turn a failed BFF payload into a user-facing message.
 *
 * `detail` is either a string (our routes and FastAPI `HTTPException`) or the
 * sanitised FastAPI validation array `[{type, loc, msg}]`. The array never
 * contains the submitted value, so it is safe to render — but the raw English
 * `msg` is not shown to an Arabic user; it is mapped by field and error type.
 */
export function describeError(payload: unknown, status: number): string {
  if (typeof payload === "object" && payload !== null && "detail" in payload) {
    const detail = (payload as { detail: unknown }).detail;
    if (typeof detail === "string") return describeDetail(detail);
    if (Array.isArray(detail)) {
      const issues = detail
        .slice(0, MAX_REPORTED_ISSUES)
        .map(describeIssue)
        .filter((message) => message !== "");
      if (issues.length > 0) return issues.join(" · ");
    }
  }
  if (status >= 500) return describeDetail("SOFRA service is unavailable.");
  return localized(GENERIC_ERRORS);
}

function describeDetail(detail: string): string {
  const entry = ERROR_MESSAGES[detail];
  return entry ? localized(entry) : detail;
}

function describeIssue(issue: unknown): string {
  if (typeof issue !== "object" || issue === null) return "";
  const { type, loc } = issue as { type?: unknown; loc?: unknown };
  const field = fieldName(loc);
  const label = field ? FIELD_LABELS[field] : undefined;
  const withLabel = (message: string) =>
    label ? `${localized(label)}: ${message}` : message;

  if (type === "missing") return withLabel(localized(FIELD_MESSAGES.missing));
  if (field === "phone") return withLabel(localized(FIELD_MESSAGES.phone));
  if (field === "password") return withLabel(localized(FIELD_MESSAGES.password));
  if (field === "code") return withLabel(localized(FIELD_MESSAGES.code));
  return localized(GENERIC_ERRORS);
}

/** `["body", "password"]` → `"password"` (pydantic prefixes `loc`). */
function fieldName(loc: unknown): string | undefined {
  if (!Array.isArray(loc)) return undefined;
  for (let index = loc.length - 1; index >= 0; index -= 1) {
    const part = loc[index];
    if (typeof part !== "string") continue;
    if (part === "body" || part === "query" || part === "path" || part === "header") {
      continue;
    }
    return part;
  }
  return undefined;
}

function localized(entry: Localized): string {
  return entry[currentLocale()];
}
