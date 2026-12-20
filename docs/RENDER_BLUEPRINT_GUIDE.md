# Render Blueprint application guide (owner-run dashboard steps)

Applies `render.yaml` (repository root) to Render project
`prj-dcgki9lbedkc73bn44og` using GitHub repository `ahmadnazzal22/SOFRA`.
No API key is needed and none must be shared in chat: every step below is a
dashboard action performed by the owner. **Stop and report back instead of
guessing whenever a screen does not match these steps or asks for payment.**

## Sequencing (read first)

1. The Blueprint is read from the **pushed** repository. The test-database
   guard fix (`SOFRA_TEST_DATABASE_NAME` + Neon project/branch pins) and the
   matching `render.yaml` env entries are currently local, uncommitted
   changes. Applying the Blueprint before they are committed and pushed
   would deploy the old guard, and test orders on Neon (`neondb`) would
   keep returning 503 by design. Commit/push these changes only under a
   separate explicit approval, then apply the Blueprint.
2. Nothing in this guide deploys, restarts, or writes to the Neon database.
   The schema/data already on Neon branch `br-late-lab-bd3c4rmo` is used
   as-is (101 tables, Alembic `v20261211_staff_role`).

## Prerequisites (owner only, never commit or chat these values)

- Neon **direct (non-pooled)** connection string for database `neondb`
  (Neon console → branch `br-late-lab-bd3c4rmo` → Connect → "Direct
  connection"). Session-level advisory locks (finance scheduler) and
  Alembic DDL break under transaction pooling, so the pooled URL must not
  be used here.
- The same URL with the schema search path appended, if not already
  present: `?options=-csearch_path%3Dsofra_core%2Cpublic`
  (use `&` instead of `?` when the string already has a query part).
- Three independently generated secrets, e.g. locally:
  `python -c "import secrets; print(secrets.token_urlsafe(48))"`
  for `AUTH_JWT_SIGNING_SECRET`, `AUTH_OTP_HMAC_SECRET`,
  `AUTH_MFA_ENCRYPTION_KEY`. Paste them only into the Render dashboard.

## Apply the Blueprint

1. Sign in at <https://dashboard.render.com> and open the SOFRA project
   (`prj-dcgki9lbedkc73bn44og`).
2. Choose **New** → **Blueprint**.
3. Connect/select GitHub repository `ahmadnazzal22/SOFRA`, branch `master`.
   Render auto-detects `render.yaml` at the repository root. If it asks for
   a Blueprint path, enter `render.yaml`.
4. Review the two services before confirming; both must show plan **Free**:
   - `sofra-backend` — Docker, `backend/Dockerfile`, context `./backend`,
     health check `/health`.
   - `sofra-frontend` — Docker, `deploy/frontend/Dockerfile`, context `.`,
     health check `/api/health`.
   If either service is offered on a paid plan or asks for billing details,
   **stop** — do not continue.
5. Confirm/apply. Render prompts for the `sync: false` variables — fill
   them in the dashboard only:
   - `DATABASE_URL` and `TEST_DATABASE_URL`: both the Neon direct URL
     above. (`SOFRA_ENVIRONMENT=test` routes sessions to
     `TEST_DATABASE_URL`; both must be set or the service cannot start.)
   - `AUTH_JWT_SIGNING_SECRET`, `AUTH_OTP_HMAC_SECRET`,
     `AUTH_MFA_ENCRYPTION_KEY`: the generated secrets.
   - `SOFRA_BACKEND_URL` (frontend service): leave until step "Wire the
     frontend" below, then set it and redeploy the frontend.
   Already set by `render.yaml` (verify, do not duplicate):
   `SOFRA_TEST_DATABASE_NAME=neondb`,
   `SOFRA_TEST_NEON_PROJECT_ID=hidden-lab-39733896`,
   `SOFRA_TEST_NEON_BRANCH_ID=br-late-lab-bd3c4rmo`,
   `SOFRA_ENVIRONMENT=test`, `SOFRA_ENABLE_TEST_CATALOG=1`,
   `SOFRA_DELIVERY_TRACKING=test`, `SOFRA_ASSISTANT_PROVIDER=deterministic`,
   payments/WhatsApp/SMS/FCM all disabled.
6. Wait for `sofra-backend` to finish its first deploy. Free services
   sleep when idle: the first request after idle can take ~a minute
   (cold start, including Neon compute wake-up). Judge health only after
   the deploy log shows the service live.

## Wire the frontend and CORS

1. Open `sofra-backend` → copy its public URL
   (`https://sofra-backend-<id>.onrender.com`).
2. Open `sofra-frontend` → **Environment** → set
   `SOFRA_BACKEND_URL` to that public backend URL exactly (no trailing
   path). Free web services cannot receive private-network traffic, so
   the public HTTPS URL is required even though both services are in the
   same project. Save; Render redeploys the frontend.
3. Optional but recommended for direct-API clients (Flutter web on GitHub
   Pages): backend **Environment** → set `SOFRA_CORS_ORIGINS` to the exact
   browser origins that must call the API cross-origin, comma-separated,
   for example the frontend's own `https://sofra-frontend-<id>.onrender.com`
   plus `https://ahmadnazzal22.github.io`. Exact origins only — wildcards
   are ignored by the backend. Save (backend restarts).

## Post-deploy verification (read-only smoke checks)

1. `GET https://sofra-backend-<id>.onrender.com/health` → `{"status":"ok"}`.
2. `GET https://sofra-frontend-<id>.onrender.com/api/health` → 200.
3. Open the frontend URL, sign in with the existing customer test account
   (credentials stay in the owner's local test env file), and confirm:
   - chat answers «السوق» with the honest no-match/price reply;
   - «وين طلبي؟» shows the real latest-order card (the orders guard now
     accepts `neondb` because the project/branch pins above match the
     Neon session GUCs; it fails closed on any other project/branch).
4. Do not send OTPs, payments, settlements, or WhatsApp messages during
   verification. All integrations stay disabled per `render.yaml`.

## Flutter surfaces (separate, later step)

The GitHub Pages builds under `/SOFRA/app/` and `/SOFRA/courier/` embed
API base `http://10.0.2.2:8000` unless built with a define. After the
backend above is live, rebuild them with the public backend URL, e.g.:

    flutter build web --release \
      --dart-define=SOFRA_API_BASE_URL=https://sofra-backend-<id>.onrender.com \
      --base-href=/SOFRA/app/

(same for `/SOFRA/courier/`). Publishing that means changing the Pages
workflow — separate approval required; prepared local builds currently
point at `http://127.0.0.1:8002` for local verification only.

## Rollback

- Bad deploy: service page → **Deployments** → redeploy the previous
  successful commit, or **Suspend** the service. Deleting a service does
  not touch Neon data.
- Bad env change: correct it under **Environment** and redeploy manually.
- Never run Alembic downgrades or data edits as a rollback step without a
  separate reviewed plan.
