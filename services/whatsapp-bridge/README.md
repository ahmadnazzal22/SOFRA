# SOFRA WhatsApp Bridge (Baileys)

An isolated Node.js service. It does not replace or modify the existing WAHA integration.

## Requirements

- Node.js 22.13 or newer (the bridge uses Baileys SQLite auth state).
- A locally controlled machine or private service network.
- An account owner's explicit approval before pairing any WhatsApp account.

## Install and run

```sh
cd services/whatsapp-bridge
cp .env.example .env
# Set independent random BRIDGE_LOCAL_TOKEN and SOFRA_WHATSAPP_WEBHOOK_HMAC_SECRET values.
npm install
npm run check
npm start
```

The service binds to 127.0.0.1 by default. Only expose it on a private network, never directly to the public internet. Every management route except `/health` requires the local bearer token.

## Session protection

Baileys auth state is stored in `var/session.sqlite`; local settings are stored in `var/settings.json`. The data directory is created with mode 0700 and files with mode 0600. The entire `var/` directory is ignored by Git. Back it up only to an encrypted, access-controlled location. Never attach or upload the session database to support tickets.

## API

- `GET /health` — liveness only.
- `GET /v1/status` — connection/session state and safe event metadata.
- `GET /v1/qr` — QR data URL while pairing; treat it as a credential.
- `GET /v1/events` — metadata only; no message text, QR, tokens, or session keys.
- `POST /v1/connect` — connect or resume the saved session.
- `POST /v1/disconnect` — disconnect without unlinking the device.
- `POST /v1/logout` — unlink the device and clear local auth state; requires `{"confirm":true}`.
- `POST /v1/settings` — change receiving setting. Outbound sending remains disabled.

## Inbound webhook

Incoming messages are normalized and delivered to the configured backend URL. The request contains the message text for application processing, but the bridge's audit events and logs never include it. Webhook headers:

- `X-Sofra-Timestamp`: Unix seconds.
- `X-Sofra-Signature`: `sha256=<hex HMAC>`.
- `X-Sofra-Event-Id`: stable event id for idempotency.

Signature input is exactly `<timestamp>.<raw request body>`. The backend must verify the raw bytes, compare signatures in constant time, reject stale timestamps, and deduplicate event IDs. Sender references are HMAC-pseudonymized using a separate domain prefix and the configured webhook secret. The bridge retries transient failures up to four attempts in-process; a process restart may interrupt an in-flight retry.

## Sending policy

There is intentionally no outbound send endpoint in this initial release. Sending is disabled and cannot be enabled from the UI. This prevents accidental OTP, auto-reply, or bulk sends. A separately reviewed outbound feature would require an explicit user approval per message.

## Risk

Baileys is an unofficial WhatsApp Web client and is not affiliated with WhatsApp. WhatsApp may change its protocol, interrupt service, or restrict the linked account. Do not pair a production account or a number without its owner's informed approval. This bridge does not automate replies or bulk messages.


## Run with the local SOFRA Docker stack

From the repository root, copy the bridge environment template and configure
both independent secrets. Then start the existing stack with the optional
overlay (the bridge port is exposed only inside the Compose network):

```sh
cp services/whatsapp-bridge/.env.example services/whatsapp-bridge/.env
docker compose -f docker-compose.yml -f docker-compose.whatsapp.yml up -d --build
```

The bridge calls the backend over the private Compose network. Its session is
kept in the named `sofra-whatsapp-bridge-data` volume. Do not publish port 8091.
