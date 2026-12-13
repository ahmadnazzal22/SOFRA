# SOFRA WAHA External Deployment

This folder prepares WAHA as an external, isolated WhatsApp provider. It does not
modify the SOFRA WhatsApp server, backend, or existing volumes.

## Important risk notice
WAHA is an unofficial WhatsApp client. Using it with a WhatsApp Business number
can violate WhatsApp Terms of Service and may lead to number bans. For SOFRA
production, the official Meta Cloud API remains the compliant option. WAHA is
provided here for technical readiness only.

## Requirements
- A VPS or host with Docker and Docker Compose.
- A public domain with DNS pointing to the host.
- A TLS certificate (Caddy handles this automatically).
- Approval from the project owner before creating any paid VPS or production deployment.

## Start
```bash
cd deploy/waha-external
cp .env.example .env
# Fill .env with strong secrets. Never commit .env.
docker compose up -d
docker compose ps
curl -H "X-Api-Key: $WAHA_API_KEY" https://$WAHA_PUBLIC_DOMAIN/health
```

## SOFRA server configuration
Set in `sofra-whatsapp-server/.env`:
```env
SOFRA_WHATSAPP_PROVIDER=waha
WAHA_BASE_URL=https://waha.example.com
WAHA_API_KEY=<same key>
WAHA_SESSION=default
WAHA_WEBHOOK_HMAC_KEY=<same hmac key>
```

Set in `backend/.env`:
```env
SOFRA_WHATSAPP_SERVER_URL=http://<sofra-whatsapp-server-host>:8090
SOFRA_WHATSAPP_INTERNAL_TOKEN=<same internal token>
SOFRA_WHATSAPP_OUTBOX_ENABLED=true
```

## Backup
```bash
docker run --rm -v sofra-waha-external-sessions:/data -v "$PWD":/backup alpine \
  tar czf /backup/waha-sessions-backup.tgz -C /data .
```

## Restore
```bash
docker run --rm -v sofra-waha-external-sessions:/data -v "$PWD":/backup alpine \
  tar xzf /backup/waha-sessions-backup.tgz -C /data
```

## Preflight
```bash
cd deploy/waha-external
bash preflight.sh
```

## Monitoring
- Check container health: `docker compose ps`
- Check logs: `docker compose logs -f waha`
- Check SOFRA server health: `curl https://<sofra-whatsapp-server>/health`
- Check WAHA health: `curl -H "X-Api-Key: $WAHA_API_KEY" https://$WAHA_PUBLIC_DOMAIN/health`
- Alert on repeated webhook 403/5xx or dead-letter growth.

## Rollback
1. Stop the stack: `docker compose down` (do not remove volumes).
2. Restore the previous `.env` or image tag if needed.
3. Restore session/media volumes from backup.
4. Start: `docker compose up -d`.
5. Verify health and a signed test webhook before resuming traffic.

## Do not
- Do not scan a QR code for the SOFRA production number without owner approval.
- Do not delete Docker volumes.
- Do not expose port 3000 directly to the internet.
- Do not commit `.env` or tokens.