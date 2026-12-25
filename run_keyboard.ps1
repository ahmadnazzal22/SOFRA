$env:SOFRA_BASE_URL='http://127.0.0.1:3101'
$env:SOFRA_TEST_PHONE='+962790000001'
$env:SOFRA_TEST_PASSWORD='UgC4MndnL9LdGcJaBfbnwmxW'
& npx playwright test tests/e2e/conversation.spec.ts --grep 'account menu supports keyboard navigation' --reporter=list 2>&1