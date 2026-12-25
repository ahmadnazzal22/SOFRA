param($BaseUrl "http://127.0.0.1:3101")
Write-Host "Running tests with base URL: $BaseUrl"
$env:SOFRA_BASE_URL = $BaseUrl
cd 'C:\dev\SOFRA'
& npx playwright test tests/e2e/a11y.spec.ts 2>&1