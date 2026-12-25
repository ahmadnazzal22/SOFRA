# Financial Technology Upgrade Research — KORSERA

**Research date:** 2026-11-21  
**Repository:** `C:\dev\SOFRA`  
**Branch:** `master`, HEAD `2c893c071228bc9effe8c988757d7cab1f0e11d3`  
**Method:** independent web research against official GitHub repositories/releases/tags, official documentation, npm registry, PyPI, font repositories and licence texts. Versions below are the latest **stable** versions found at execution time. Prereleases/nightlies were not selected.

This document supersedes the adoption section of `FINANCIAL_TECHNOLOGY_RESEARCH.md`. It records what was researched, what was chosen, what was rejected, and why. It does **not** by itself claim implementation; implementation evidence is recorded in the final remediation report.

---

## 0. Current project baseline

| Area | Current installed/pinned | Latest stable found | Decision |
|---|---:|---:|---|
| Node | 26.13.0 | — | keep |
| npm | 11.20.0 | — | keep |
| Next.js | 16.4.5 | 16.4.6 (2026-11-09) | **no bulk update**; only upgrade if a chosen library requires it |
| React | 19.3.0 | 19.3.1 (2026-10-14) | **no bulk update**; all chosen peers accept 19.3.0 |
| Python | 3.14.7 | — | keep |
| FastAPI | 0.162.3 | 0.165.0 (2026-11-18) | **no bulk update**; unrelated to this remediation |
| SQLAlchemy | 2.1.8 | 2.1.9 (2026-11-16) | **no bulk update**; 2.x remains compatible |
| Alembic | 1.20.1 | 1.20.1 (2026-10-22) | keep |
| psycopg | 3.3.8 | 3.3.9 (2026-11-12) | keep/verify; no runtime change needed |
| pytest | 9.2.0 | 9.2.0 (2026-10-27) | keep |
| PostgreSQL | 18.7 installed | 18.7 current minor; PG19 released 2026-11-19 | **18.7 chosen** to match repo baseline |

Evidence: local venv metadata, `backend/uv.lock`, `package.json`, `npm ls --depth=0`, `pg_ctl --version`, plus npm/PyPI/GitHub release pages linked below.

---

## A. Financial Dashboard UI

### A.1 Charting

| Candidate | Latest stable / date | Licence | Official sources | React 19 / Next 16 fit | Maintenance | Strengths | Weaknesses / risks | Verdict |
|---|---|---|---|---|---|---|---|---|
| **Recharts** | **3.11.0**, 2026-11-17 | MIT | [GitHub](https://github.com/recharts/recharts) · [npm](https://www.npmjs.com/package/recharts) · [registry](https://registry.npmjs.org/recharts) · [releases](https://github.com/recharts/recharts/releases) | Peer accepts React 19; client component required by Next App Router | Very active (repo pushed 2026-11-20) | Composable SVG charts, declarative API, accessibility layer, shadcn chart pattern built on v3 | v3 is a breaking refactor vs v2; `react-is` must match React; SVG not ideal for very large series | **CHOSEN** — enough for KPI trend, revenue/expense, cash-flow and COD charts without heavy runtime |
| Apache ECharts + echarts-for-react | ECharts 6.1.0 (2026-05-19), wrapper 3.1.0 (2026-11-17) | Apache-2.0 / MIT | [ECharts](https://github.com/apache/echarts) · [wrapper](https://github.com/hustcc/echarts-for-react) · [npm](https://www.npmjs.com/package/echarts) | Works client-side; wrapper peer allows React 19 | Core active, wrapper release recent after long gap | Richest chart types, canvas for large data, candlesticks | Imperative `option` objects, larger bundle, extra peer, no shadcn alignment | **REJECTED** — no candlestick/market requirement in KORSERA finance dashboard |
| Chart.js + react-chartjs-2 | 4.6.1 (2026-10-22) / 5.3.1 (2025-10-27) | MIT | [Chart.js](https://github.com/chartjs/Chart.js) · [wrapper](https://github.com/reactchartjs/react-chartjs-2) · [npm](https://www.npmjs.com/package/chart.js) | React 19 peer supported, client-only | Core active; wrapper npm release ~13 months old | Stable canvas renderer | Manual registration boilerplate; stale wrapper; no advantage over Recharts here | **REJECTED** |
| Visx | 4.0.0, 2026-06-11 | MIT | [airbnb/visx](https://github.com/airbnb/visx) · [npm](https://www.npmjs.com/package/@visx/visx) | React 19 peer | Slower cadence | Maximum design control, low-level D3 primitives | Axes/tooltips/legends must be built manually; more code to maintain | **REJECTED** — over-engineering |
| Nivo | 0.99.0, 2025-05-23 | MIT | [plouc/nivo](https://github.com/plouc/nivo) · [npm](https://www.npmjs.com/package/@nivo/core) | React 19 supported | No release in ~18 months; still pre-1.0 | Good default aesthetics | Stale release cadence, heavy dependency graph | **REJECTED** — maintenance risk |
| Lightweight Charts | 5.3.0, 2026-11-10 | Apache-2.0 | [tradingview/lightweight-charts](https://github.com/tradingview/lightweight-charts) · [npm](https://www.npmjs.com/package/lightweight-charts) | Framework-agnostic, client `useEffect` | Very active | ~35 KB canvas, streaming, OHLC/volume | Imperative API, limited chart types, no declarative React wrapper | **REJECTED for now** — no OHLC/streaming price requirement |
| Highcharts | 13.1.1, 2026-09-20 | **Proprietary/commercial** for most SaaS use | [highcharts](https://github.com/highcharts/highcharts) · [licence](https://www.highcharts.com/license) | React wrapper exists | Active | Enterprise financial features | Paid licence; no authorization to purchase | **REJECTED** — licence/cost |

### A.2 Advanced data tables

| Candidate | Latest stable / date | Licence | Official sources | Fit | Strengths | Weaknesses / risks | Verdict |
|---|---|---|---|---|---|---|---|
| **TanStack Table** | **9.3.1**, 2026-10-12 (v8 line ended 8.21.3, 2025-04-14) | MIT | [TanStack/table](https://github.com/TanStack/table) · [npm](https://www.npmjs.com/package/@tanstack/react-table) · [docs](https://tanstack.com/table/latest) | Headless, React 18+; client component | Sorting/filtering/pagination/selection, tree-shakeable features, no styling lock-in | v9 API differs from common v8 examples | **CHOSEN** — search/sort/pagination for journal/audit/ledger tables with no UI lock-in |
| MUI X DataGrid | 9.18.0, 2026-11-13 | MIT Community; Pro/Premium commercial | [mui-x](https://github.com/mui/mui-x) · [licensing](https://mui.com/x/introduction/licensing/) | React 19 peers; needs MUI system + Emotion | Polished virtualization/editing | Heavy design-system lock-in; advanced export/filtering paid | **REJECTED** |
| AG Grid | 36.3.0, 2026-11-04 | MIT Community; Enterprise commercial | [ag-grid](https://github.com/ag-grid/ag-grid) · [licensing](https://www.ag-grid.com/javascript-data-grid/licensing/) | React 19 peer | Very fast full-featured grid | Large bundle; pivot/export/server-side row model paid | **REJECTED** — overkill and licence risk |
| shadcn/ui table/data-table pattern | CLI 4.23.0, 2026-10-27 | MIT | [shadcn-ui](https://github.com/shadcn-ui/ui) · [docs](https://ui.shadcn.com/docs/components/base/data-table) | Copy-paste client components | RTL examples, own your code, pairs with TanStack | Requires Tailwind code ownership; adds generated files to maintain | **REJECTED as full CLI adoption** — project uses CSS modules; use native semantic tables + TanStack state instead |

### A.3 Date range filters

| Candidate | Latest stable / date | Licence | Official sources | Verdict |
|---|---|---|---|---|
| react-day-picker | 10.0.2, 2026-09-30 | MIT | [GitHub](https://github.com/gpbl/react-day-picker) · [npm](https://www.npmjs.com/package/react-day-picker) | Evaluated; supports `mode="range"`, locale/RTL. **Not added** — existing native date inputs already satisfy the two-date filter, are accessible, and avoid another date/timezone dependency. |
| shadcn Calendar / Date Picker | CLI 4.23.0 | MIT | [docs](https://ui.shadcn.com/docs/components/base/calendar) | Evaluated; rejected with full CLI adoption for same reason. |
| react-datepicker | 9.1.0, 2025-12-19 | MIT | [GitHub](https://github.com/Hacker0x01/react-datepicker) · [npm](https://www.npmjs.com/package/react-datepicker) | **REJECTED** — requires `date-fns-tz`, older styling model, slower cadence. |
| Mantine Dates | 9.8.2, 2026-11-20 | MIT | [GitHub](https://github.com/mantinedev/mantine) · [npm](https://www.npmjs.com/package/@mantine/dates) | **REJECTED** — pulls Mantine design system and dayjs lock-in. |

### A.4 RTL / a11y / responsive

| Candidate | Latest stable / date | Licence | Verdict |
|---|---|---|---|
| Native `dir="rtl"` + CSS logical properties / container queries | platform | — | **CHOSEN** — existing CSS module can use `inset-inline-*`, `margin-inline-*`, logical text alignment without new dependency. |
| Tailwind CSS | 4.3.5, 2026-11-06 | MIT | Already dev dependency; no new decision. Keep existing CSS-module identity. |
| next-intl | 4.15.3, 2026-11-19 | MIT | **REJECTED** — single-locale Arabic UI; no routing/localization requirement. |
| Radix primitives / react-aria-components | Radix 1.3.1 (2026-10-12) / React Aria 1.22.1 (2026-10-09) | MIT / Apache-2.0 | **REJECTED** — no new primitives needed; improve semantic HTML/ARIA directly. |
| @axe-core/playwright | 4.14.0, 2026-10-15 | MPL-2.0 | Optional for later dedicated a11y CI; `axe-core` already installed. Not required for this remediation. |

**Dashboard decision:** add only `recharts@3.11.0` (+ matching `react-is`) and `@tanstack/react-table@9.3.1`. Do not update Next/React wholesale. Keep interactive chart/table wrappers in `'use client'` files and load chart code lazily where practical. Every chart must be fed by the existing finance APIs/ledger reports; no synthetic series.

---

## B. Arabic PDF and RTL reports

### B.1 PDF engines

| Candidate | Latest stable / date | Licence | Official sources | Strengths | Weaknesses / risks | Verdict |
|---|---|---|---|---|---|---|
| **WeasyPrint** | **70.0**, 2026-09-08 | BSD | [PyPI](https://pypi.org/project/weasyprint/70.0/) · [release](https://github.com/Kozea/WeasyPrint/releases/tag/v70.0) · [docs](https://doc.courtbouillon.org/weasyprint/stable/first_steps.html) · [changelog](https://doc.courtbouillon.org/weasyprint/stable/changelog.html) | HTML/CSS → PDF; Pango + HarfBuzz shaping/bidi; automatic font embedding/subsetting; searchable text; `thead { display: table-header-group }`; `@page` headers/footers; no paid licence | Requires native Pango/fontconfig/HarfBuzz; Windows/slim container install risk; complex RTL must be visually verified | **CHOSEN primary** — best fit for real Arabic/RTL multi-page reports from FastAPI |
| Playwright Chromium (existing repo tool) | Node 1.65.1 (2026-11-13) / Python 1.65.2 (2026-11-14) | Apache-2.0 | [npm](https://www.npmjs.com/package/playwright) · [PyPI](https://pypi.org/project/playwright/) · [GitHub](https://github.com/microsoft/playwright) | Browser-accurate bidi/shaping; embedded fonts; searchable text; strong multi-page table/CSS support | Browser binaries in runtime; heavier fallback | **FALLBACK only** — use if WeasyPrint cannot be installed in the approved environment |
| ReportLab | 5.1.0, 2026-10-22 | BSD | [PyPI](https://pypi.org/project/reportlab/5.1.0/) · [Arabic docs](https://docs.reportlab.com/rl-arabic/) | Mature PDF primitives, Platypus tables, TTF embedding | Arabic/HarfBuzz/RTL added in 4.4.0 but explicitly experimental; needs `rlbidi`; less mature than Pango | **REJECTED as primary** |
| xhtml2pdf | 0.2.28, 2026-10-25 | Apache-2.0 | [PyPI](https://pypi.org/project/xhtml2pdf/0.2.28/) · [GitHub](https://github.com/xhtml2pdf/xhtml2pdf) | Pure Python on ReportLab, `@font-face`, headers/footers | Rapid 0.2.x churn, weaker CSS/RTL fidelity, Cairo needed for SVG | **REJECTED** |
| fpdf2 | 2.9.0, 2026-10-29 | LGPLv3 | [PyPI](https://pypi.org/project/fpdf2/2.9.0/) · [shaping docs](https://py-pdf.github.io/fpdf2/TextShaping.html) | HarfBuzz shaping since 2.7.5, bidi since 2.7.8, searchable text | Manual layout for multi-page tables/headers; LGPL obligations | **REJECTED as primary**; viable small-report fallback |
| PyMuPDF | 2.1, 2026-11-02 | AGPL-3.0 or commercial | [PyPI](https://pypi.org/project/pymupdf/2.1/) · [licensing](https://pymupdf.io/licensing) | Excellent inspection/extraction/redaction | AGPL obligations for networked service; not an Arabic layout engine | **REJECTED** for authoring; may be used only as an extraction test oracle if licence permits |
| borb | 3.0.9, 2026-08-03 | AGPL-3.0-or-later; paid tiers for cloud/closed use | [PyPI](https://pypi.org/project/borb/3.0.9/) | Pure Python authoring | Paid cloud/closed-source tiers; Arabic not first-class; bus factor | **REJECTED** |
| pdfme | 6.2.8, 2026-10-21 | MIT | [npm](https://www.npmjs.com/package/@pdfme/generator) · [GitHub](https://github.com/pdfme/pdfme) | Active Node template engine | Wrong stack for Python FastAPI; Arabic shaping not clearly first-class | **REJECTED** |
| pdfkit / wkhtmltopdf | 1.0.0 (2021) / 0.12.6 (2020) | MIT / old QtWebKit | [pdfkit](https://pypi.org/project/pdfkit/1.0.0/) · [wkhtmltopdf](https://github.com/wkhtmltopdf/wkhtmltopdf/releases/tag/0.12.6) | Simple wrapper | Archived engine, weak modern CSS/Arabic, known SSRF CVE-2022-35583 | **REJECTED strongly** |
| Puppeteer | 25.18.1, 2026-11-17 | Apache-2.0 | [GitHub](https://github.com/puppeteer/puppeteer/releases/tag/puppeteer-v25.18.1) | Chromium-quality Arabic/RTL | Duplicates Playwright already in repo | **REJECTED** |
| Apache FOP | 2.12, 2026-10-20 | Apache-2.0 | [status](https://xmlgraphics.apache.org/fop/status.html) · [complex scripts](https://xmlgraphics.apache.org/fop/2.12/complexscripts.html) | Real complex-script support | Java/XSL-FO stack mismatch | **REJECTED** |

### B.2 Arabic fonts

All selected fonts are **SIL Open Font License 1.1**, permitting embedding/subsetting/redistribution when the OFL text and copyright notice are included. Do not sell the font standalone; respect Reserved Font Names.

| Font | Source / version | Licence | Verdict |
|---|---|---|---|
| **Noto Sans Arabic** | [google/fonts OFL](https://github.com/google/fonts/blob/main/ofl/notosansarabic/OFL.txt) · [source](https://github.com/notofonts/arabic) · `NotoSansArabic[wdth,wght].ttf`, release v2.012 | SIL OFL 1.1, © 2022 The Noto Project Authors | **CHOSEN primary** — excellent HarfBuzz coverage, variable weight/width, self-hostable |
| IBM Plex Sans Arabic | [IBM licence](https://github.com/IBM/plex/blob/master/packages/plex-sans-arabic/LICENSE.txt) · [Google OFL](https://github.com/google/fonts/blob/main/ofl/ibmplexsansarabic/OFL.txt) | SIL OFL 1.1, © IBM, Reserved Font Name “Plex” | CHOSEN business/UI alternative; use TTF, not WOFF-only package |
| Amiri | [source](https://github.com/aliftype/amiri) · [OFL](https://github.com/aliftype/amiri/blob/main/OFL.txt) | SIL OFL 1.1 | CHOSEN Naskh alternative for long-form text |
| Cairo | [source](https://github.com/Gue3bara/Cairo) · [OFL](https://github.com/google/fonts/blob/main/ofl/cairo/OFL.txt) | SIL OFL 1.1 | CHOSEN modern sans alternative |
| Tajawal | [source](https://github.com/googlefonts/tajawal) · [OFL](https://github.com/googlefonts/tajawal/blob/main/OFL.txt) | SIL OFL 1.1 | CHOSEN clean UI alternative |
| Aeonik | [CoType](https://cotypefoundry.com/our-fonts/aeonik) · [EULA](https://pangrampangram.com/pages/eula) | Commercial | **REJECTED** — paid licence, embedding restrictions |

**Implementation guardrails:** never rasterize text; never use `arabic-reshaper` presentation forms for production searchability. Use real Unicode text, `<html lang="ar" dir="rtl">`, `direction: rtl`, self-hosted TTF via `@font-face`, `thead { display: table-header-group }`, `break-inside: avoid`, `@page` headers/footers, and verify extracted Arabic with `pypdf`/`pdftotext`. If WeasyPrint native libraries are unavailable, the implementation must mark Arabic PDF as BLOCKED or use the documented Playwright fallback; it must not silently return `?`.

**Verified environment decision (2026-11-21):** `weasyprint==70.0` was installed and imported, but this Windows host cannot load `libgobject-2.0-0` (Pango/GLib native stack missing). The documented Playwright Chromium fallback is therefore active. A round-trip test showed that Chromium maps Noto Sans Arabic glyphs to Arabic presentation forms, which are not searchable; this matches an independent [13-font round-trip report](https://dev.to/support_confileo_ce7442eb/i-printed-arabic-to-pdf-with-13-fonts-only-one-produced-text-you-can-search-4he0). The self-hosted SIL OFL **Amiri Regular/Bold** fonts were selected for the fallback because Chromium preserves real Arabic letters and correct lam-alef order with them. [`pypdf==7.1.1`](https://pypi.org/project/pypdf/7.1.1/) is the test-only extraction oracle. WeasyPrint remains an optional extra for environments that provide the native libraries.

---

## C. RBAC / IDOR and security testing

| Candidate | Latest stable / date | Licence | Official sources | Strengths | Weaknesses / risks | Verdict |
|---|---|---|---|---|---|---|
| pytest | 9.2.0, 2026-10-27 | MIT | [PyPI](https://pypi.org/project/pytest/) · [GitHub](https://github.com/pytest-dev/pytest) | Existing suite standard; parametrization | 9.x plugin compatibility must be checked | **CHOSEN / already installed** |
| pytest-asyncio | 1.5.0, 2026-11-12 | Apache-2.0 | [PyPI](https://pypi.org/project/pytest-asyncio/) · [docs](https://pytest-asyncio.readthedocs.io/) | Async FastAPI tests | Strict mode must be configured | **CHOSEN / already installed** |
| httpx | 0.28.1, 2024-12-06 | BSD-3-Clause | [PyPI](https://pypi.org/project/httpx/) · [GitHub](https://github.com/encode/httpx) | Required by FastAPI TestClient | Slow release cadence | **CHOSEN / already installed** |
| PyJWT | 2.15.1, 2026-09-28 | MIT | [PyPI](https://pypi.org/project/PyJWT/) · [GitHub](https://github.com/jpadilla/pyjwt) | Independent oracle for adversarial JWT vectors | Must remain test-only; do not replace custom runtime token code now | **CHOSEN as test oracle / already installed** |
| stdlib `hmac`/`hashlib` | Python 3.14.7 | PSF-2.0 | [docs](https://docs.python.org/3/library/hmac.html) | Raw-byte HMAC + `compare_digest`, zero deps | Key rotation/header parsing must be written carefully | **CHOSEN for webhook verification** |
| Hypothesis | 6.170.17, 2026-11-20 | MPL-2.0 | [PyPI](https://pypi.org/project/hypothesis/) | Strong invariant fuzzing for tenant isolation | Extra weak-copyleft dev dep; explicit role matrices are clearer here | **REJECTED for minimal core suite**; optional future invariant job |
| Polyfactory | 3.5.0, 2026-10-21 | MIT | [PyPI](https://pypi.org/project/polyfactory/) | Pydantic/dataclass factories | Redundant with explicit fixtures for seven actors | **REJECTED** |
| pytest-xdist | 3.8.0, 2025-07-01 | MIT | [PyPI](https://pypi.org/project/pytest-xdist/) · [issue #1407](https://github.com/pytest-dev/pytest-xdist/issues/1407) | Parallel tests | Known break with pytest 9.2.0 (“no active workers”) | **REJECTED** until fixed |
| Schemathesis | 4.33.4, 2026-11-12 | MIT | [PyPI](https://pypi.org/project/schemathesis/) | OpenAPI fuzzing | Not RBAC-aware, noisy, requires pytest<10 | **REJECTED** for this suite |
| OWASP ZAP / Burp / mitmproxy | ZAP 2.17.0 / Burp 2026.11.2 / mitmproxy 12.3 | Apache / proprietary / MIT | [ZAP](https://www.zaproxy.org/download/) · [Burp](https://portswigger.net/burp/releases) · [mitmproxy](https://www.mitmproxy.org/posts/releases/mitmproxy-12.3) | Useful manual DAST/replay | Not deterministic for tenant-level IDOR regressions; external tooling | **REJECTED for automated core** |
| Playwright / @playwright/test | Python 1.65.2 / Node 1.65.1 | Apache-2.0 | [PyPI](https://pypi.org/project/playwright/) · [npm](https://www.npmjs.com/package/@playwright/test) | Real browser/session flow | Heavy; no real credentials available | **RETAIN existing**; real-auth browser run remains BLOCKED without approved credentials |

**Security-testing decision:** use real RBAC rows in ephemeral PostgreSQL and parametrized explicit actor/resource matrices. No new RBAC framework, no monkeypatch-only success, no weakened assertions. Existing pytest/httpx/PyJWT/Playwright are sufficient.

---

## D. Webhook security

| Candidate | Stable version / date | Licence | Official sources | Verdict |
|---|---|---|---|---|
| Python stdlib HMAC (`hmac.compare_digest`) | Python 3.14.7 | PSF-2.0 | [docs](https://docs.python.org/3/library/hmac.html) · [OWASP Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Webhook_Security_Cheat_Sheet.html) | **CHOSEN** — deterministic raw-byte signature verification with constant-time comparison |
| Standard Webhooks spec | spec revision, Apache-2.0 repo | Apache-2.0 | [spec](https://github.com/standard-webhooks/standard-webhooks/blob/main/spec/standard-webhooks.md) · [site](https://www.standardwebhooks.com/) | **CHOSEN as design reference only** — signed `webhook-id`, timestamp, multiple signatures; do not change existing provider header format without need |
| standardwebhooks Python | 1.3.0, 2026-11-17 | MIT | [PyPI](https://pypi.org/project/standardwebhooks/) | **REJECTED** — no provider uses that format today; add only when a real provider adopts it |
| Stripe Python SDK | 17.1.0, 2026-11-19 | MIT | [PyPI](https://pypi.org/project/stripe/) · [signature docs](https://docs.stripe.com/webhooks/signatures) | **REJECTED** — Stripe-specific and heavier; official docs used as pattern reference for raw body/timestamp/dedupe |
| Svix Python | 2.10.0, 2026-11-09 | MIT | [PyPI](https://pypi.org/project/svix/) | **REJECTED** — vendor coupling without Svix delivery |
| ngrok / localtunnel / webhook.site | SaaS/local tools | proprietary / MIT | [ngrok](https://ngrok.com/docs/agent) · [localtunnel](https://github.com/localtunnel/localtunnel) · [webhook.site](https://docs.webhook.site/) | **REJECTED** — external calls and non-deterministic; no external provider calls allowed |

**Webhook decision:** keep a provider adapter registry with a generic HMAC-SHA256 adapter; remove admin JWT from the provider-facing route; verify raw bytes, timestamp, event identity, provider/intent binding, idempotency, ordering, and duplicate/replay/delay cases locally. No real provider secret or network call. Audit logs must be redacted.

---

## E. PostgreSQL integration and migration testing

| Candidate | Latest stable / date | Licence | Official sources | Strengths | Weaknesses / risks | Verdict |
|---|---|---|---|---|---|---|
| **PostgreSQL 18.7** | 18.7 released 2026-11-12; major 18 release 2025-09-25, support until 2030-11-14 | PostgreSQL Licence | [versioning](https://www.postgresql.org/support/versioning/) · [release news](https://www.postgresql.org/about/news/postgresql-187-1712-1616-1520-1425-and-19-rc-2-released-3442/) · [licence](https://www.postgresql.org/about/licence/) | Matches repo baseline and installed binaries; extension compatibility | Must not use shared 55620 instance | **CHOSEN** |
| PostgreSQL 19.0 | 2026-11-19, support until 2031-11-19 | PostgreSQL Licence | [announcement](https://www.postgresql.org/about/news/postgresql-19-released-3449/) | Longer runway | Two days old; diverges from production major; extension matrix settling | **REJECTED** |
| **pytest-postgresql** | 10.0.0, 2026-11-04 | LGPL-3.0-or-later | [PyPI](https://pypi.org/project/pytest-postgresql/10.0.0/) · [GitHub](https://github.com/dbfixtures/pytest-postgresql) · [changelog](https://github.com/dbfixtures/pytest-postgresql/blob/v10.0.0/CHANGES.rst) | Temporary datadir + random port; local `pg_ctl`; Windows support; no Docker/compose/volume | 17 days old, breaking vs 9.x; needs local binaries | **CHOSEN as dev-only fixture helper** if install succeeds |
| testcontainers-python | 4.15.0, 2026-07-24 | Apache-2.0 | [docs](https://testcontainers-python.readthedocs.io/en/latest/) · [PyPI](https://pypi.org/project/testcontainers/4.15.0) | Real PostGIS image parity, random mapped port, auto-removal | Requires Docker daemon/image pull/Ryuk; no infra changes allowed | **OPTIONAL CI path only; rejected as required local path** |
| pytest-docker | 3.2.6, 2026-10-16 | MIT | [PyPI](https://pypi.org/project/pytest-docker/3.2.6) | Simple compose fixtures | Needs new compose file/ports; hard `pytest<10` cap | **REJECTED** |
| embedded-postgres | 18.6.3, 2026-09-07 | Apache-2.0 | [PyPI](https://pypi.org/project/embedded-postgres/18.6.3/) · [GitHub](https://github.com/kainpl/embedded-postgres) | Self-contained wheels | Version drift, no PostGIS, very new project, Windows permission trap | **REJECTED as primary** |
| pgserver / testing.postgresql / pg_tmp | 0.1.4 (2024) / 1.3.0 (2016) / unversioned | varies | [pgserver](https://pypi.org/project/pgserver/0.1.4/) · [testing.postgresql](https://pypi.org/project/testing.postgresql/1.3.0/) · [pg_tmp](http://eradman.com/ephemeralpg/) | Original temp-PG approaches | Stale/unmaintained or Unix-only | **REJECTED** |
| Alembic | 1.20.1, 2026-10-22 | MIT | [PyPI](https://pypi.org/project/alembic/1.20.1/) · [docs](https://alembic.sqlalchemy.org/en/latest/) | Programmatic `Config(attributes["connection"])`, `upgrade`, `current(check_heads=True)` | Repo guard requires DB name `sofra_test` on ephemeral cluster only | **CHOSEN / already installed** |
| SQLAlchemy | 2.1.9 latest; 2.1.8 installed | MIT | [PyPI](https://pypi.org/project/SQLAlchemy/2.1.9/) | Current 2.x API | no need to upgrade for this task | **CHOSEN 2.x / keep installed** |
| psycopg | 3.3.9 latest; 3.3.8 installed | LGPL-3.0-only | [PyPI](https://pypi.org/project/psycopg/3.3.9/) | Current driver, URL normalization in repo | no need to upgrade | **CHOSEN / keep installed** |
| psycopg_pool | 3.3.3, 2026-09-22 | LGPL-3.0-only | [PyPI](https://pypi.org/project/psycopg_pool/3.3.3/) | Bounded connections for stress tests | Extra dep only for stress tests | **REJECTED for core suite** |
| Transaction tools | PostgreSQL docs | PostgreSQL Licence | [isolation](https://www.postgresql.org/docs/current/transaction-iso.html) · [locking](https://www.postgresql.org/docs/current/explicit-locking.html) · [advisory locks](https://www.postgresql.org/docs/current/functions-admin.html#FUNCTIONS-ADVISORY-LOCKS) | SERIALIZABLE/40001, `FOR UPDATE`, advisory locks | Application must retry 40001 | **CHOSEN as techniques** |

**PostgreSQL decision:** use an ephemeral local PG 18.7 cluster created with `initdb`/`pg_ctl` in a temp directory on a random port, database named `sofra_test` **only inside that ephemeral cluster** to satisfy existing guards, programmatic Alembic upgrade/current/downgrade/upgrade, and direct multi-connection SQL for locking/rollback/concurrency assertions. Fail fast if resolved host/port equals the shared `127.0.0.1:55620` stack. No Docker, compose file, volume, port mapping, shared DB, or production migration.

---

## F. Final adoption list

### Add / update

| Package | Version | Environment | Reason |
|---|---:|---|---|
| `recharts` | 3.11.0 | frontend runtime | Ledger-linked charts required by dashboard upgrade |
| `react-is` | 19.3.0 | frontend runtime/peer | Recharts 3 peer requirement; installed with `--save-exact` |
| `@tanstack/react-table` | 9.3.1 | frontend runtime | Search/sort/pagination for finance tables |
| `weasyprint` | 70.0 | backend runtime | Real Arabic/RTL PDF; conditional on native library availability |
| `pytest-postgresql` | 10.0.0 | backend dev only | Ephemeral isolated PG 18.7 integration tests |

### Keep / do not bulk-update

Next 16.4.5, React 19.3.0, FastAPI 0.162.3, SQLAlchemy 2.1.8, Alembic 1.20.1, psycopg 3.3.8, pytest 9.2.0, httpx 0.28.1, PyJWT 2.15.1, Playwright 1.65.x, argon2-cffi 25.1.0, cryptography 50.0.2.

### Do not add

ECharts, Chart.js, Visx, Nivo, Highcharts, MUI X, AG Grid, Mantine Dates, wkhtmltopdf, ReportLab-as-primary, PyMuPDF authoring, borb, Svix, Standard Webhooks runtime package, ngrok/localtunnel/webhook.site, pytest-xdist, Schemathesis, fastapi-users, passlib/python-jose.

---

## G. Sources and reproducibility notes

Versions and release dates were fetched from official registries/repos on 2026-11-21. Registry evidence includes `https://registry.npmjs.org/<package>` (`dist-tags.latest` and `time[version]`), `https://pypi.org/project/<package>/<version>/`, and GitHub Releases APIs/pages. Compatibility was checked against `peerDependencies` (npm) and `Requires-Python`/metadata (PyPI). Maintenance was assessed from release dates and repository `pushed_at` values. Local compatibility was measured from installed metadata and `npm ls --depth=0`.

No bundle/download/install command was treated as proof of compatibility; each selected library must still pass the project’s compile, lint, build, and targeted tests after installation. If any selected dependency cannot be installed within the stated constraints, its requirement must be marked BLOCKED or implemented with the documented fallback — never silently replaced with a fake or weaker implementation.

---

## H. Phase 9 implementation verification

Installed exactly (exit 0): `npm install --save-exact recharts@3.11.0 @tanstack/react-table@9.3.1 react-is@19.3.0` → `added 43 packages, changed 1 package`. `package.json` pins all three versions; `package-lock.json` was updated by that command only.

Local API sources checked before coding: `node_modules/next/dist/docs/01-app/03-api-reference/01-directives/use-client.md`, `node_modules/@tanstack/react-table/skills/getting-started/SKILL.md`, `node_modules/@tanstack/table-core/skills/table-features/SKILL.md` and its `sorting.md`, `global-filtering.md`, `pagination.md`, plus installed `.d.ts` files for `useTable`, `tableFeatures`, `createColumnHelper`, and `FlexRender`. TanStack v9 requires feature registration and `useTable`; the v8 `useReactTable`/`getCoreRowModel` pattern was not used.

Implemented files: `app/manage/finance/finance-command-center.tsx`, `app/manage/finance/finance-data-table.tsx`, `app/manage/finance/finance-charts.tsx`, `app/manage/finance/finance-command-center.module.css`. Charts are presentational wrappers over ledger-derived overview/payables values; the reusable table provides search, sortable headers, pagination, row selection and detail panels. Semantic tables and screen-reader-only data tables are retained for accessibility, and the layout is RTL/responsive.

Final static evidence: `npx tsc --noEmit` exit 0; targeted `npx eslint app/manage/finance/page.tsx app/manage/finance/finance-command-center.tsx app/manage/finance/finance-data-table.tsx app/manage/finance/finance-charts.tsx` exit 0 with 0 warnings; `npx next build` exit 0 (`✓ Compiled successfully`, TypeScript completed, 16/16 static pages). `npm audit --omit=dev --json` exit 0 with 0 production vulnerabilities; initial `npm audit --json` exit 1 with 7 moderate dev-only transitive advisories (`minimatch` → `@typescript-eslint/*` → `typescript-eslint`); final exit 0 / 0 vulnerabilities after the pinned `typescript-eslint@8.73.0` override, without an unauthorized bulk update.

Browser static evidence: `npx next start -p 3101` served `http://127.0.0.1:3101/manage/finance` as `سُفرة | المركز المالي · سُفرة`. Accessibility snapshot/evaluation confirmed the headings `اتجاهات الفترة من الدفتر` and `المستحققات حسب الطرف`, one search input, six sortable header buttons, two pagination buttons, one detail control, and a semantic table. Finance API requests returned 502 because no backend/auth service was started; no JavaScript exception was observed. Populated search/sort/pagination/drill-down was not claimed because no real authenticated credentials or ledger fixture were authorized; the local preview process was stopped after verification.
