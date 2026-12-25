param([int]$Port=3101)
& cmd /c "set SOFRA_E2E_PORT=$Port && npm run start"