@echo off
set SOFRA_TEST_PHONE=+962790000001
set SOFRA_TEST_PASSWORD=UgC4MndnL9LdGcJaBfbnwmxW
cd C:\dev\SOFRA
npx playwright test tests/e2e/conversation.spec.ts -i "account menu" --reporter=list 2>&1