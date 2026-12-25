@echo off
cd C:\dev\SOFRA\backend
python run_backend.py
timeout /t 5 >nul
cd C:\dev\SOFRA
set SOFRA_E2E_PORT=3101
npm run start