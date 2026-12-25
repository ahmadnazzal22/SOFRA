# SOFRA WhatsApp Server — Operations Notes

## Single-instance policy
- Rate limiting is process-local. This service is supported as a single instance only.
- Multi-instance deployment is NOT supported without replacing the rate limiter and queue claim strategy.
- Do not claim multi-instance support in production documentation.

## SQLite persistence
- Database path: `SOFRA_WHATSAPP_DB_PATH` (default `./data/whatsapp.db`).
- WAL mode is enabled (`PRAGMA journal_mode=WAL`).
- Back up both the main DB file and its `-wal` and `-shm` siblings, or run `PRAGMA wal_checkpoint(TRUNCATE)` before copying.
- Restore by stopping the service, replacing the DB files, and restarting.

## Backup procedure
1. Stop the service or ensure no writes.
2. Copy `whatsapp.db`, `whatsapp.db-wal`, `whatsapp.db-shm`.
3. Store backups outside the container volume.

## Restore procedure
1. Stop the service.
2. Replace DB files with backup set.
3. Start the service and check `/ready`.

## Failure handling
- Non-retryable 4xx errors are dead-lettered immediately.
- Retryable errors use exponential backoff and respect `Retry-After`.
- Messages remain in SQLite across restarts.

## Security
- Production requires `META_APP_SECRET`; webhook endpoint fails closed when it is missing.
- Internal endpoints require bearer token.
- No secrets are logged.