@echo off
cd C:\dev\SOFRA
echo Starting frontend...
npx next start -p 3101 >nul 2>&1 &
timeout /t 3 >nul
echo Running tests...
set SOFRA_E2E_PORT=3101
cd C:\dev\SOFRA
powershell -NoProfile -ExecutionPolicy Bypass -Command "& 'C:\dev\SOFRA\run_test_axe.ps1'" 2>&1