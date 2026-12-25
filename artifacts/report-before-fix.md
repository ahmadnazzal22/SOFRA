# Isolated CSP verification report

Base: http://127.0.0.1:3199
Generated: 2026-12-23T19:17:54.323Z

## Summary by interface

| interface | states | checks passed | CSP violations | console CSP | console errors | failed requests | screenshots |
| --- | --- | --- | --- | --- | --- | --- | --- |
| customer | 26 | 48/48 | 0 | 0 | 0 | 0 | 26 |
| courier | 22 | 32/40 | 0 | 0 | 4 | 0 | 22 |
| restaurant | 16 | 48/52 | 0 | 0 | 0 | 0 | 18 |
| restaurant-management | 2 | 15/15 | 0 | 0 | 0 | 0 | 5 |
| admin | 9 | 22/22 | 0 | 0 | 2 | 0 | 11 |
| error-page | 4 | 6/12 | 10 | 10 | 4 | 0 | 4 |

## Failing checks

- **courier/ar/390x844/login-anonymous** :: login button is a real submit control :: button type=button (default Button type is "button")

'button' !== 'submit'

- **courier/ar/390x844/offers-toast** :: toast is rendered after reject action :: locator.waitFor: Timeout 2500ms exceeded.
Call log:
[2m  - waiting for locator('#courier-nav-offers-panel [class*=toast]').first() to be visible[22m

- **courier/ar/1440x900/login-anonymous** :: login button is a real submit control :: button type=button (default Button type is "button")

'button' !== 'submit'

- **courier/ar/1440x900/offers-toast** :: toast is rendered after reject action :: locator.waitFor: Timeout 2500ms exceeded.
Call log:
[2m  - waiting for locator('#courier-nav-offers-panel [class*=toast]').first() to be visible[22m

- **courier/en/390x844/login-anonymous** :: login button is a real submit control :: button type=button (default Button type is "button")

'button' !== 'submit'

- **courier/en/390x844/offers-toast** :: toast is rendered after reject action :: locator.waitFor: Timeout 2500ms exceeded.
Call log:
[2m  - waiting for locator('#courier-nav-offers-panel [class*=toast]').first() to be visible[22m

- **courier/en/1440x900/login-anonymous** :: login button is a real submit control :: button type=button (default Button type is "button")

'button' !== 'submit'

- **courier/en/1440x900/offers-toast** :: toast is rendered after reject action :: locator.waitFor: Timeout 2500ms exceeded.
Call log:
[2m  - waiting for locator('#courier-nav-offers-panel [class*=toast]').first() to be visible[22m

- **restaurant/ar/390x844/orders+toast** :: sidebar nav is reachable above the scrim :: nav button hit-test lands on DIV.ciswAq_scrim
- **restaurant/ar/390x844/sidebar-scrim** :: background scroll is locked while nav open :: page scrolled to 342 behind scrim; overflow={"body":"clip visible","html":"visible"}

342 !== 0

- **restaurant/en/390x844/orders+toast** :: sidebar nav is reachable above the scrim :: nav button hit-test lands on DIV.ciswAq_scrim
- **restaurant/en/390x844/sidebar-scrim** :: background scroll is locked while nav open :: page scrolled to 342 behind scrim; overflow={"body":"clip visible","html":"visible"}

342 !== 0

- **error-page/rtl/390x844/not-found** :: inline <style> of the error document is applied :: h1 border-right=0px (0px means the <style> was blocked)

'0px' !== '1px'

- **error-page/rtl/390x844/not-found** :: inline style attributes of the error document are applied :: display=block (block means style attribute blocked)

'block' !== 'flex'

- **error-page/rtl/390x844/global-error** :: inline <style> of the error document is applied :: --next-error-bg is unset ()
- **error-page/rtl/1440x900/not-found** :: inline <style> of the error document is applied :: h1 border-right=0px (0px means the <style> was blocked)

'0px' !== '1px'

- **error-page/rtl/1440x900/not-found** :: inline style attributes of the error document are applied :: display=block (block means style attribute blocked)

'block' !== 'flex'

- **error-page/rtl/1440x900/global-error** :: inline <style> of the error document is applied :: --next-error-bg is unset ()

## CSP violations

- error-page/rtl/390x844/not-found [event] style-src-attr blocked=inline sample=
- error-page/rtl/390x844/not-found [event] style-src-elem blocked=inline sample=
- error-page/rtl/390x844/not-found [console]  blocked= sample=[error] Applying inline style violates the following Content Security Policy directive 'style-src 'self' 'unsafe-hashes' 'sha256-62bzXi2UhdWpYgtGCqraCZs6PtBsZ0N+iYsYwCmJyFM=' 'sha256-A+uDk22eA51dyqK3XKcDHuv+89qNT14AKBRcP
- error-page/rtl/390x844/not-found [console]  blocked= sample=[error] Applying inline style violates the following Content Security Policy directive 'style-src 'self' 'unsafe-hashes' 'sha256-62bzXi2UhdWpYgtGCqraCZs6PtBsZ0N+iYsYwCmJyFM=' 'sha256-A+uDk22eA51dyqK3XKcDHuv+89qNT14AKBRcP
- error-page/rtl/390x844/global-error [event] style-src-elem blocked=inline sample=
- error-page/rtl/390x844/global-error [event] style-src-attr blocked=inline sample=
- error-page/rtl/390x844/global-error [event] style-src-elem blocked=inline sample=
- error-page/rtl/390x844/global-error [console]  blocked= sample=[error] Applying inline style violates the following Content Security Policy directive 'style-src 'self' 'unsafe-hashes' 'sha256-62bzXi2UhdWpYgtGCqraCZs6PtBsZ0N+iYsYwCmJyFM=' 'sha256-A+uDk22eA51dyqK3XKcDHuv+89qNT14AKBRcP
- error-page/rtl/390x844/global-error [console]  blocked= sample=[error] Applying inline style violates the following Content Security Policy directive 'style-src 'self' 'unsafe-hashes' 'sha256-62bzXi2UhdWpYgtGCqraCZs6PtBsZ0N+iYsYwCmJyFM=' 'sha256-A+uDk22eA51dyqK3XKcDHuv+89qNT14AKBRcP
- error-page/rtl/390x844/global-error [console]  blocked= sample=[error] Applying inline style violates the following Content Security Policy directive 'style-src 'self' 'unsafe-hashes' 'sha256-62bzXi2UhdWpYgtGCqraCZs6PtBsZ0N+iYsYwCmJyFM=' 'sha256-A+uDk22eA51dyqK3XKcDHuv+89qNT14AKBRcP
- error-page/rtl/1440x900/not-found [event] style-src-attr blocked=inline sample=
- error-page/rtl/1440x900/not-found [event] style-src-elem blocked=inline sample=
- error-page/rtl/1440x900/not-found [console]  blocked= sample=[error] Applying inline style violates the following Content Security Policy directive 'style-src 'self' 'unsafe-hashes' 'sha256-62bzXi2UhdWpYgtGCqraCZs6PtBsZ0N+iYsYwCmJyFM=' 'sha256-A+uDk22eA51dyqK3XKcDHuv+89qNT14AKBRcP
- error-page/rtl/1440x900/not-found [console]  blocked= sample=[error] Applying inline style violates the following Content Security Policy directive 'style-src 'self' 'unsafe-hashes' 'sha256-62bzXi2UhdWpYgtGCqraCZs6PtBsZ0N+iYsYwCmJyFM=' 'sha256-A+uDk22eA51dyqK3XKcDHuv+89qNT14AKBRcP
- error-page/rtl/1440x900/global-error [event] style-src-elem blocked=inline sample=
- error-page/rtl/1440x900/global-error [event] style-src-attr blocked=inline sample=
- error-page/rtl/1440x900/global-error [event] style-src-elem blocked=inline sample=
- error-page/rtl/1440x900/global-error [console]  blocked= sample=[error] Applying inline style violates the following Content Security Policy directive 'style-src 'self' 'unsafe-hashes' 'sha256-62bzXi2UhdWpYgtGCqraCZs6PtBsZ0N+iYsYwCmJyFM=' 'sha256-A+uDk22eA51dyqK3XKcDHuv+89qNT14AKBRcP
- error-page/rtl/1440x900/global-error [console]  blocked= sample=[error] Applying inline style violates the following Content Security Policy directive 'style-src 'self' 'unsafe-hashes' 'sha256-62bzXi2UhdWpYgtGCqraCZs6PtBsZ0N+iYsYwCmJyFM=' 'sha256-A+uDk22eA51dyqK3XKcDHuv+89qNT14AKBRcP
- error-page/rtl/1440x900/global-error [console]  blocked= sample=[error] Applying inline style violates the following Content Security Policy directive 'style-src 'self' 'unsafe-hashes' 'sha256-62bzXi2UhdWpYgtGCqraCZs6PtBsZ0N+iYsYwCmJyFM=' 'sha256-A+uDk22eA51dyqK3XKcDHuv+89qNT14AKBRcP

## Notes

- admin/rtl/390x844/console: 390 sidebar computed: {"position":"fixed","display":"flex","width":"390px","height":"99.25px","overflowX":"visible"}
