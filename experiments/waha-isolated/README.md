# WAHA Isolated Evaluation

This folder is an isolated experiment only. It does not modify SOFRA's existing
WhatsApp server, backend, Docker Compose, or volumes.

## Isolation rules
- Do not use the SOFRA Jordan/Palestine number or any number linked to the current Meta account.
- Do not scan a QR code for a SOFRA number.
- Bind only to `127.0.0.1`.
- Use only a new Docker volume with the `waha-isolated-*` prefix.
- Do not put production secrets in this folder.

## Pinned image
- `devlikeapro/waha:gows-2026.10.1`
- Engine: `GOWS` (no browser, lower resource use)

## Commands
```bash
cd experiments/waha-isolated
docker compose up -d
docker compose ps
curl -H "X-Api-Key: $WAHA_API_KEY" http://127.0.0.1:3100/health
```

Stop and remove:
```bash
docker compose down
```

Remove volumes only if the experiment is finished:
```bash
docker volume rm waha-isolated-sessions waha-isolated-media
```

## Security notes
- WAHA is an unofficial WhatsApp client. Using it can violate WhatsApp Terms of Service and risk number bans.
- WAHA Core is free and Apache-2.0 licensed, but Core supports one session and no media.
- Media, multiple sessions, and some storage backends require paid Plus/PRO versions.
- For SOFRA production, the official Meta Cloud API remains the only compliant option.