#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 1 ]]; then
  echo "Usage: $0 <sessions-backup.tgz> [media-backup.tgz]" >&2
  exit 1
fi

sessions_backup="$1"
media_backup="${2:-}"

docker run --rm \
  -v sofra-waha-external-sessions:/data \
  -v "$(pwd)":/backup \
  alpine \
  tar xzf "/backup/$sessions_backup" -C /data

if [[ -n "$media_backup" ]]; then
  docker run --rm \
    -v sofra-waha-external-media:/data \
    -v "$(pwd)":/backup \
    alpine \
    tar xzf "/backup/$media_backup" -C /data
fi

echo "Restore completed. Restart the stack with: docker compose up -d"