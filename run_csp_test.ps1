$env:SOFRA_BASE_URL = 'http://127.0.0.1:3101'
cd 'C:\dev\SOFRA'
& npx playwright test tests/e2e/security-headers.spec.ts 2>&1