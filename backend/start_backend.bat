@echo off
REM Local test backend.
REM
REM Port 8001, not 8000: another SOFRA working copy on this machine already
REM listens on 8000 (and on 3000 for its UI), so this repo uses 8001/3001 and
REM never touches that copy.
REM
REM Database: the approved sofra_test database, this project's own schema.
REM   public  = the older SOFRA schema already living in sofra_test
REM   sofra_core = this project's tables (migrations + catalog + users)
REM The search_path below makes every unqualified query resolve to sofra_core
REM first and still find the PostGIS types installed in public.
REM Always run from this file's own folder: start_dev_stack.bat launches us from
REM the repository root, where .venv\Scripts\python.exe does not exist.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Backend virtualenv missing: "%~dp0.venv"
  exit /b 1
)

REM A leftover SOFRA_TESTING from a shell would make the app refuse to start.
set SOFRA_TESTING=

set DATABASE_URL=postgresql+psycopg://sofra_test_user:local-dev-only-not-a-secret@127.0.0.1:5432/sofra_test?options=-csearch_path%%3Dsofra_core%%2Cpublic
set TEST_DATABASE_URL=%DATABASE_URL%
set SOFRA_TEST_DATABASE_NAME=sofra_test
set SOFRA_DB_SCHEMA=sofra_core
set SOFRA_ENVIRONMENT=test
set SOFRA_OTP_CONSOLE=true
set SOFRA_ASSISTANT_PROVIDER=ollama
REM 1.5B is the only local model that finishes a grounded turn inside 60 s on this CPU.
set SOFRA_OLLAMA_MODEL=qwen2.5:1.5b
set SOFRA_OLLAMA_BASE_URL=http://127.0.0.1:11434
REM Keep one turn inside the UI wait budget: the model call stops at 65 s and
REM the runtime stops the whole turn at 60 s.
set SOFRA_OLLAMA_TIMEOUT_SECONDS=65
set SOFRA_ASSISTANT_TURN_TIMEOUT_SECONDS=60
set SOFRA_ENABLE_TEST_CATALOG=1
set AUTH_JWT_SIGNING_SECRET=jjjjjjjjjjjjjjjjjjjjjjjjjjjjjjjj
set AUTH_JWT_ALGORITHM=HS256
set AUTH_JWT_ISSUER=sofra-test
set AUTH_JWT_AUDIENCE=sofra-test-api
set AUTH_OTP_HMAC_SECRET=oooooooooooooooooooooooooooooooo
REM The MFA key is a secret, so it lives in the git-ignored .env.mfa.local.
if not exist "%~dp0..\.env.mfa.local" (
  echo Missing .env.mfa.local with AUTH_MFA_ENCRYPTION_KEY.
  exit /b 1
)
for /f "usebackq eol=# tokens=1,* delims==" %%A in ("%~dp0..\.env.mfa.local") do set "%%A=%%B"
set AUTH_WHATSAPP_ENABLED=false
set AUTH_SMS_ENABLED=false
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001
