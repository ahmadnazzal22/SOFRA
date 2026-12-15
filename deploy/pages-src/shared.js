/* SOFRA Pages interfaces — shared i18n + honest API client.
 *
 * No fake data is ever produced here: when no backend base URL is
 * configured (window.SOFRA_API_BASE, ?api=…, or localStorage
 * "sofra_api_base"), every API call rejects with BACKEND_NOT_CONFIGURED
 * and the UI shows the unavailable state verbatim.
 */
(function () {
  "use strict";

  var DICT = {
    ar: {
      langName: "English",
      backendUnavailable: "الخادم غير مهيأ بعد — هذه الواجهة تعمل بوضع العرض فقط حتى يُربط خادم SOFRA معتمد.",
      backendUnreachable: "تعذر الوصول إلى خادم SOFRA. تحقق من الرابط وحاول مجدداً.",
      retry: "إعادة المحاولة",
      signIn: "تسجيل الدخول",
      phone: "رقم الهاتف",
      password: "كلمة المرور",
      username: "اسم المستخدم",
      signedIn: "تم تسجيل الدخول",
      signedOut: "أنت مسجل الخروج",
      signOut: "تسجيل الخروج",
      loading: "جارٍ التحميل…",
      noDataYet: "لا توجد بيانات بعد.",
      locationOn: "الموقع متاح — ستُرسل التحديثات إلى الخادم عند ربطه.",
      locationOff: "تعذر الحصول على الموقع. تحقق من إذن المتصفح.",
      getLocation: "الحصول على موقعي الآن",
    },
    en: {
      langName: "العربية",
      backendUnavailable: "Backend not configured yet — this interface is in preview mode until an approved SOFRA server is connected.",
      backendUnreachable: "Could not reach the SOFRA server. Check the connection and try again.",
      retry: "Retry",
      signIn: "Sign in",
      phone: "Phone number",
      password: "Password",
      username: "Username",
      signedIn: "Signed in",
      signedOut: "You are signed out",
      signOut: "Sign out",
      loading: "Loading…",
      noDataYet: "No data yet.",
      locationOn: "Location acquired — updates will be sent to the server once connected.",
      locationOff: "Could not get your location. Check browser permission.",
      getLocation: "Get my current location",
    },
  };

  var lang = localStorage.getItem("sofra.pages.lang") || "ar";
  if (lang !== "ar" && lang !== "en") lang = "ar";

  function t(key) {
    return (DICT[lang] && DICT[lang][key]) || DICT.ar[key] || key;
  }

  function applyLang() {
    document.documentElement.lang = lang;
    document.documentElement.dir = lang === "ar" ? "rtl" : "ltr";
    document.querySelectorAll("[data-i18n]").forEach(function (el) {
      var k = el.getAttribute("data-i18n");
      if (DICT[lang] && DICT[lang][k] !== undefined) el.textContent = DICT[lang][k];
    });
    document.querySelectorAll("[data-i18n-ph]").forEach(function (el) {
      var k = el.getAttribute("data-i18n-ph");
      if (DICT[lang] && DICT[lang][k] !== undefined) el.placeholder = DICT[lang][k];
    });
    var btn = document.getElementById("lang-toggle");
    if (btn) btn.textContent = t("langName");
  }

  function toggleLang() {
    lang = lang === "ar" ? "en" : "ar";
    try { localStorage.setItem("sofra.pages.lang", lang); } catch (e) { /* private mode */ }
    applyLang();
    document.dispatchEvent(new CustomEvent("sofra-lang-change", { detail: { lang: lang } }));
  }

  var params = new URLSearchParams(window.location.search);
  var apiBase = window.SOFRA_API_BASE || params.get("api") || "";
  if (!apiBase) {
    try { apiBase = localStorage.getItem("sofra_api_base") || ""; } catch (e) { apiBase = ""; }
  }
  if (params.get("api")) {
    try { localStorage.setItem("sofra_api_base", params.get("api")); } catch (e) { /* ignore */ }
    apiBase = params.get("api");
  }
  apiBase = String(apiBase || "").replace(/\/+$/, "");

  function token() {
    try { return sessionStorage.getItem("sofra_access_token") || ""; } catch (e) { return ""; }
  }

  async function apiFetch(path, options) {
    if (!apiBase) {
      var err = new Error("BACKEND_NOT_CONFIGURED");
      err.code = "BACKEND_NOT_CONFIGURED";
      throw err;
    }
    var opts = options || {};
    var headers = Object.assign({ "Content-Type": "application/json", Accept: "application/json" }, opts.headers || {});
    var tok = token();
    if (tok) headers.Authorization = "Bearer " + tok;
    var res;
    try {
      res = await fetch(apiBase + path, Object.assign({}, opts, { headers: headers }));
    } catch (e) {
      var net = new Error("BACKEND_UNREACHABLE");
      net.code = "BACKEND_UNREACHABLE";
      throw net;
    }
    var payload = null;
    try { payload = await res.json(); } catch (e) { payload = null; }
    if (!res.ok) {
      var apiErr = new Error((payload && payload.detail) || "HTTP " + res.status);
      apiErr.status = res.status;
      apiErr.payload = payload;
      throw apiErr;
    }
    return payload;
  }

  function showBackendError(el, err) {
    if (!el) return;
    el.classList.remove("hidden");
    el.classList.add("error");
    if (err && err.code === "BACKEND_NOT_CONFIGURED") {
      el.textContent = t("backendUnavailable");
    } else if (err && err.code === "BACKEND_UNREACHABLE") {
      el.textContent = t("backendUnreachable");
    } else {
      el.textContent = (err && err.message) || t("backendUnreachable");
    }
  }

  function wireSignIn(formId, msgId, onSuccess, path, bodyBuilder) {
    var form = document.getElementById(formId);
    var msg = document.getElementById(msgId);
    if (!form) return;
    form.addEventListener("submit", async function (ev) {
      ev.preventDefault();
      var fd = new FormData(form);
      try {
        var payload = await apiFetch(path || "/auth/login", {
          method: "POST",
          body: JSON.stringify(bodyBuilder(fd)),
        });
        if (payload && payload.access_token) {
          try { sessionStorage.setItem("sofra_access_token", payload.access_token); } catch (e) { /* ignore */ }
        }
        if (msg) { msg.classList.remove("hidden", "error"); msg.textContent = t("signedIn"); }
        if (onSuccess) onSuccess(payload);
      } catch (err) {
        showBackendError(msg, err);
      }
    });
  }

  window.SofraPages = {
    t: t,
    getLang: function () { return lang; },
    applyLang: applyLang,
    toggleLang: toggleLang,
    apiBase: function () { return apiBase; },
    apiFetch: apiFetch,
    showBackendError: showBackendError,
    wireSignIn: wireSignIn,
    token: token,
  };

  document.addEventListener("DOMContentLoaded", function () {
    applyLang();
    var btn = document.getElementById("lang-toggle");
    if (btn) btn.addEventListener("click", toggleLang);
  });
})();
