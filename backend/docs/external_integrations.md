# External integration activation

No paid or credentialed external provider is enabled by default. Unit tests use
injected transports and do not contact providers.

## Assistant model

`POST /assistant/chat` requires an `AssistantModelAdapter` installed on
`app.state.assistant_model_adapter`; otherwise it returns `503`. The adapter
must implement the provider-neutral `complete(messages, tools)` contract and
return a validated assistant turn. Before installation, select a provider,
approve the model/data-sharing policy, store credentials outside source control,
and verify tool-call limits and user authorization end to end. The model cannot
create an order; a customer must confirm through the authenticated order API.

## OTP delivery

The delivery path is WhatsApp first with SMS fallback. Both providers remain
disabled unless explicitly enabled and fully configured:

| Purpose | Environment variables |
|---|---|
| WhatsApp / Meta Cloud API | `AUTH_WHATSAPP_ENABLED`, `AUTH_WHATSAPP_API_URL`, `AUTH_WHATSAPP_ACCESS_TOKEN`, `AUTH_WHATSAPP_PHONE_NUMBER_ID` |
| SMS / Twilio fallback | `AUTH_SMS_ENABLED`, `AUTH_SMS_API_URL`, `AUTH_TWILIO_ACCOUNT_SID`, `AUTH_TWILIO_AUTH_TOKEN`, `AUTH_TWILIO_FROM_NUMBER` |
| Retry limits | `AUTH_OTP_PROVIDER_TIMEOUT_SECONDS`, `AUTH_OTP_PROVIDER_MAX_ATTEMPTS` |

Use a secret store or protected deployment environment; never put tokens in
tracked `.env` files or logs. Configure the provider account, sender, destination
permissions and approved message/template policy before activation. A timeout
can happen after a provider accepted a message, so retries or fallback may
deliver a duplicate. Live delivery has not been tested.

## Payments (Phase 3)

Provider selected: **PayTabs** (Jordan region) — hosted payment page, JOD
settlement, Visa/Mastercard, 3-D Secure 2.0, PCI SAQ A. No card data reaches
SOFRA; only the hosted `redirect_url` is returned to the client.

Activation environment variables (never committed; set in the deployment secret
store):

- `PAYTABS_ENABLED=true`
- `PAYTABS_PROFILE_ID=<merchant profile id>`
- `PAYTABS_SERVER_KEY=<server key>`
- `PAYTABS_REGION=jordan` (optional, defaults to jordan)
- `PAYTABS_CALLBACK_URL=https://<host>/finance/webhooks/paytabs` (PayTabs IPN)
- `PAYTABS_RETURN_URL=https://<host>/payment/return`

Until these are set, `get_payment_provider()` fails closed and Visa checkout
returns `503`. Cash on Delivery is always available and records a COD payment
intent plus a COD collection on delivery.

Customer-facing endpoints:
- `POST /finance/payment-intents/customer` with `{"order_id", "idempotency_key", "method": "visa"|"cod"}`.
- `GET /finance/payment-intents/{id}/customer` for the owning customer.
- `POST /finance/webhooks/paytabs` (PayTabs IPN, HMAC-SHA256 verified).

Visa success is confirmed only by the signed PayTabs IPN; the customer's return
to the success page is not trusted. Cash collection is recorded by the assigned
courier or an admin and is idempotent per order.

## Delivery pricing and real locations

The existing quote/order path uses only explicitly tagged `sofra_test`
fixtures, PostGIS distance checks and `test_fixture` fees. No production
delivery tariff, address/geocoding provider or real branch coordinates are
configured. Confirm business rules and verified branch/location data before
enabling production quotes or delivery.