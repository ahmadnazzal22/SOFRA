#!/usr/bin/env bash
set -euo pipefail

required_vars=(
  WAHA_PUBLIC_DOMAIN
  WAHA_API_KEY
  WAHA_WEBHOOK_HMAC_KEY
  SOFRA_WHATSAPP_WEBHOOK_URL
)

if [[ ! -f .env ]]; then
  echo "ERROR: .env is missing. Copy .env.example to .env first." >&2
  exit 1
fi

set -a
# shellcheck disable=SC1091
source .env
set +a

for var in "${required_vars[@]}"; do
  if [[ -z "${!var:-}" ]]; then
    echo "ERROR: $var is empty in .env" >&2
    exit 1
  fi
done

if ! command -v docker >/dev/null 2>&1; then
  echo "ERROR: docker is not installed" >&2
  exit 1
fi

if ! docker compose version >/dev/null 2>&1; then
  echo "ERROR: docker compose is not available" >&2
  exit 1
fi

docker compose config >/dev/null
echo "Preflight OK: environment and compose configuration are valid."