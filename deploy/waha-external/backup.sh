#!/usr/bin/env bash
set -euo pipefail

backup_dir="${1:-./backups}"
mkdir -p "$backup_dir"
timestamp="$(date -u +%Y%m%dT%H%M%SZ)"

docker run --rm \
  -v sofra-waha-external-sessions:/data \
  -v "$(pwd)/$backup_dir":/backup \
  alpine \
  tar czf "/backup/waha-sessions-${timestamp}.tgz" -C /data .

docker run --rm \
  -v sofra-waha-external-media:/data \
  -v "$(pwd)/$backup_dir":/backup \
  alpine \
  tar czf "/backup/waha-media-${timestamp}.tgz" -C /data .

echo "Backup created in $backup_dir"