#!/usr/bin/env bash
cd /c/dev/SOFRA/backend
export SOFRA_ENVIRONMENT=test
export TEST_DATABASE_URL='postgresql+psycopg://sofra_test_user:SuperSecretTempPass123!@127.0.0.1:5432/sofra_test?options=-csearch_path%3Dsofra_core%2Cpublic'
export SOFRA_OLLAMA_MODEL=qwen2.5:3b-instruct-q4_K_M
export SOFRA_ASSISTANT_PROVIDER=ollama
export SOFRA_OTP_CONSOLE=true
export SOFRA_ENABLE_TEST_CATALOG=1
exec .venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8002
