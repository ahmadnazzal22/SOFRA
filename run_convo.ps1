$env:SOFRA_BASE_URL='http://127.0.0.1:3101'
$env:SOFRA_TEST_PHONE='+962790000001'
$env:SOFRA_TEST_PASSWORD='UgC4MndnL9LdGcJaBfbnwmxW'
& npx playwright test tests/e2e/conversation.spec.ts 2>&1