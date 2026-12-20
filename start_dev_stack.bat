@echo off
REM One stable local run path for this working copy.
REM
REM   UI      : http://127.0.0.1:3001   (the existing UI, unchanged design)
REM   Backend : http://127.0.0.1:8001   (this repo)
REM   Database: sofra_test, schema sofra_core
REM
REM 3000/8000 are used by a different SOFRA working copy on this machine and are
REM deliberately left alone. Build the UI once with "npm run build" before the
REM first start: this script only starts the already-built app.
setlocal
set ROOT=%~dp0

if not exist "%ROOT%backend\.venv\Scripts\python.exe" (
  echo Backend virtualenv missing: "%ROOT%backend\.venv"
  exit /b 1
)
if not exist "%ROOT%.next\BUILD_ID" (
  echo Built UI missing. Run: npm run build
  exit /b 1
)

start "SOFRA backend 8001" cmd /c ""%ROOT%backend\start_backend.bat""
timeout /t 5 /nobreak >nul

set SOFRA_BACKEND_URL=http://127.0.0.1:8001
start "SOFRA UI 3001" cmd /c "cd /d "%ROOT%" && npx next start --port 3001 --hostname 127.0.0.1"
echo.
echo UI       : http://127.0.0.1:3001
echo Backend  : http://127.0.0.1:8001
echo Database : sofra_test (schema sofra_core)
endlocal
