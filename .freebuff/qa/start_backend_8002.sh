#!/usr/bin/env bash
# QA stack: real backend with the local Ollama model on port 8002.
cd "$(dirname "$0")/../../backend" || exit 1
export DATABASE_URL='postgresql+psycopg://sofra_test_user:local-dev-only-not-a-secret@127.0.0.1:5432/sofra_test?options=-csearch_path%3Dsofra_core%2Cpublic'
export TEST_DATABASE_URL="$DATABASE_URL"
export SOFRA_TEST_DATABASE_NAME=sofra_test SOFRA_DB_SCHEMA=sofra_core
export SOFRA_ENVIRONMENT=test SOFRA_ENV=development SOFRA_OTP_CONSOLE=true
export SOFRA_ASSISTANT_PROVIDER=ollama
export SOFRA_OLLAMA_MODEL="${SOFRA_OLLAMA_MODEL:-qwen2.5:1.5b}"
export SOFRA_OLLAMA_BASE_URL=http://127.0.0.1:11434
export SOFRA_OLLAMA_TIMEOUT_SECONDS=65
export SOFRA_ASSISTANT_TURN_TIMEOUT_SECONDS=60
export SOFRA_ENABLE_TEST_CATALOG=1
export AUTH_JWT_SIGNING_SECRET=jjjjjjjjjjjjjjjjjjjjjjjjjjjjjjjj AUTH_JWT_ALGORITHM=HS256
export AUTH_JWT_ISSUER=sofra-test AUTH_JWT_AUDIENCE=sofra-test-api
export AUTH_OTP_HMAC_SECRET=oooooooooooooooooooooooooooooooo
export AUTH_MFA_ENCRYPTION_KEY=EsYWAFosRfLXLGSPFq3cZUnWXOS6nkiPDPzlZADTvL4
export AUTH_WHATSAPP_ENABLED=false AUTH_SMS_ENABLED=false
unset SOFRA_TESTING
exec ./.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8002
