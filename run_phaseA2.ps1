$env:SOFRA_BASE_URL = 'http://127.0.0.1:3101'
$env:SOFRA_TEST_PHONE = '+962790000001'
$env:SOFRA_TEST_PASSWORD = 'UgC4MndnL9LdGcJaBfbnwmxW'
cd 'C:\dev\SOFRA'
& npx playwright test tests/e2e/a11y.spec.ts tests/e2e/conversation.spec.ts tests/e2e/customer-order-lifecycle.spec.ts 2>&1