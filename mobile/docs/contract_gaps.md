# SOFRA Flutter — Backend Contract Gaps

The following customer-facing capabilities are **not** present in the current backend
(Partner API only). The Flutter app implements clean integration boundaries and
returns documented empty/error states until these endpoints exist.

1. **Public catalog search** (`GET /catalog/search?q=...`) — the app's chat
   search currently targets this endpoint; the backend only exposes partner-scoped
   catalog (`/partner/stores/{store}/branches/{branch}/menus/{menu}/catalog`).
   The `CatalogRepository` interface isolates this gap; `HttpCatalogRepository`
   can be swapped for a partner-scoped adapter without UI changes.

2. **Customer registration/login** — backend auth endpoints exist (`/auth/register`,
   `/auth/login`, `/auth/verify-phone`); wired via `HttpAuthRepository`.

3. **Order placement / cart submission** — not available. Draft order stays local;
   the UI states "order completion unavailable."

4. **Order history / status** — not available. Profile screen placeholder.

5. **Location-based restaurant discovery** — no public endpoint; location screen
   stores coordinates locally for future use.

6. **AI assistant streaming** — not available; chat uses direct catalog search.
   Conversation models (`ChatEntry`, `CatalogSearchResult`) are structured for
   future tool-result cards and streaming.
