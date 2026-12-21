@echo off
set SOFRA_ASSISTANT_PROVIDER=
set SOFRA_OLLAMA_MODEL=dummy
set AUTH_JWT_SIGNING_SECRET=%1
set AUTH_OTP_HMAC_SECRET=%2
set AUTH_MFA_ENCRYPTION_KEY=%3
set TEST_DATABASE_URL=postgresql+psycopg://sofra:local-dev-only-not-a-secret@127.0.0.1:5432/sofra_test
set SOFRA_TESTING=1
python -m uvicorn app.main:app --host 127.0.0.1 --port 8002
