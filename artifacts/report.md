# Isolated CSP verification report

Base: http://127.0.0.1:3199
Generated: 2026-12-23T19:22:43.916Z

## Summary by interface

| interface | states | checks passed | CSP violations | console CSP | console errors | failed requests | screenshots |
| --- | --- | --- | --- | --- | --- | --- | --- |
| customer | 26 | 48/48 | 0 | 0 | 0 | 0 | 26 |
| courier | 22 | 32/40 | 0 | 0 | 4 | 0 | 22 |
| restaurant | 16 | 48/52 | 0 | 0 | 0 | 0 | 18 |
| restaurant-management | 2 | 15/15 | 0 | 0 | 0 | 0 | 5 |
| admin | 9 | 22/22 | 0 | 0 | 2 | 0 | 11 |
| error-page | 4 | 12/12 | 0 | 0 | 4 | 0 | 4 |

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


## CSP violations

None.

## Notes

- admin/rtl/390x844/console: 390 sidebar computed: {"position":"fixed","display":"flex","width":"390px","height":"99.25px","overflowX":"visible"}

## Screenshot index

- customer/ar/390x844/branches: `artifacts/screenshots/001-customer-ar-390x844-branches.png`
- customer/ar/390x844/menu: `artifacts/screenshots/002-customer-ar-390x844-menu.png`
- customer/ar/390x844/orders: `artifacts/screenshots/003-customer-ar-390x844-orders.png`
- customer/ar/390x844/cart-empty: `artifacts/screenshots/004-customer-ar-390x844-cart.png`
- customer/ar/390x844/account: `artifacts/screenshots/005-customer-ar-390x844-account.png`
- customer/ar/768x1024/branches: `artifacts/screenshots/006-customer-ar-768x1024-branches.png`
- customer/ar/1440x900/branches: `artifacts/screenshots/007-customer-ar-1440x900-branches.png`
- customer/ar/1440x900/menu: `artifacts/screenshots/008-customer-ar-1440x900-menu.png`
- customer/ar/1440x900/orders: `artifacts/screenshots/009-customer-ar-1440x900-orders.png`
- customer/ar/1440x900/cart-empty: `artifacts/screenshots/010-customer-ar-1440x900-cart.png`
- customer/ar/1440x900/account: `artifacts/screenshots/011-customer-ar-1440x900-account.png`
- customer/ar/390x844/loading: `artifacts/screenshots/012-customer-ar-390x844-loading.png`
- customer/ar/1440x900/loading: `artifacts/screenshots/013-customer-ar-1440x900-loading.png`
- customer/en/390x844/branches: `artifacts/screenshots/014-customer-en-390x844-branches.png`
- customer/en/390x844/menu: `artifacts/screenshots/015-customer-en-390x844-menu.png`
- customer/en/390x844/orders: `artifacts/screenshots/016-customer-en-390x844-orders.png`
- customer/en/390x844/cart-empty: `artifacts/screenshots/017-customer-en-390x844-cart.png`
- customer/en/390x844/account: `artifacts/screenshots/018-customer-en-390x844-account.png`
- customer/en/768x1024/branches: `artifacts/screenshots/019-customer-en-768x1024-branches.png`
- customer/en/1440x900/branches: `artifacts/screenshots/020-customer-en-1440x900-branches.png`
- customer/en/1440x900/menu: `artifacts/screenshots/021-customer-en-1440x900-menu.png`
- customer/en/1440x900/orders: `artifacts/screenshots/022-customer-en-1440x900-orders.png`
- customer/en/1440x900/cart-empty: `artifacts/screenshots/023-customer-en-1440x900-cart.png`
- customer/en/1440x900/account: `artifacts/screenshots/024-customer-en-1440x900-account.png`
- customer/en/390x844/loading: `artifacts/screenshots/025-customer-en-390x844-loading.png`
- customer/en/1440x900/loading: `artifacts/screenshots/026-customer-en-1440x900-loading.png`
- courier/ar/390x844/deliveries: `artifacts/screenshots/027-courier-ar-390x844-deliveries.png`
- courier/ar/768x1024/deliveries: `artifacts/screenshots/028-courier-ar-768x1024-deliveries.png`
- courier/ar/1440x900/deliveries: `artifacts/screenshots/029-courier-ar-1440x900-deliveries.png`
- courier/ar/390x844/login-anonymous: `artifacts/screenshots/030-courier-ar-390x844-login.png`
- courier/ar/390x844/offers-toast: `artifacts/screenshots/031-courier-ar-390x844-offers.png`
- courier/ar/390x844/wallet: `artifacts/screenshots/032-courier-ar-390x844-wallet.png`
- courier/ar/390x844/loading: `artifacts/screenshots/033-courier-ar-390x844-loading.png`
- courier/ar/1440x900/login-anonymous: `artifacts/screenshots/034-courier-ar-1440x900-login.png`
- courier/ar/1440x900/offers-toast: `artifacts/screenshots/035-courier-ar-1440x900-offers.png`
- courier/ar/1440x900/wallet: `artifacts/screenshots/036-courier-ar-1440x900-wallet.png`
- courier/ar/1440x900/loading: `artifacts/screenshots/037-courier-ar-1440x900-loading.png`
- courier/en/390x844/deliveries: `artifacts/screenshots/038-courier-en-390x844-deliveries.png`
- courier/en/768x1024/deliveries: `artifacts/screenshots/039-courier-en-768x1024-deliveries.png`
- courier/en/1440x900/deliveries: `artifacts/screenshots/040-courier-en-1440x900-deliveries.png`
- courier/en/390x844/login-anonymous: `artifacts/screenshots/041-courier-en-390x844-login.png`
- courier/en/390x844/offers-toast: `artifacts/screenshots/042-courier-en-390x844-offers.png`
- courier/en/390x844/wallet: `artifacts/screenshots/043-courier-en-390x844-wallet.png`
- courier/en/390x844/loading: `artifacts/screenshots/044-courier-en-390x844-loading.png`
- courier/en/1440x900/login-anonymous: `artifacts/screenshots/045-courier-en-1440x900-login.png`
- courier/en/1440x900/offers-toast: `artifacts/screenshots/046-courier-en-1440x900-offers.png`
- courier/en/1440x900/wallet: `artifacts/screenshots/047-courier-en-1440x900-wallet.png`
- courier/en/1440x900/loading: `artifacts/screenshots/048-courier-en-1440x900-loading.png`
- restaurant/ar/390x844/dashboard: `artifacts/screenshots/049-restaurant-ar-390x844-dashboard.png`
- restaurant/ar/390x844/orders+toast: `artifacts/screenshots/050-restaurant-ar-390x844-orders-toast.png`
- restaurant/ar/768x1024/dashboard: `artifacts/screenshots/051-restaurant-ar-768x1024-dashboard.png`
- restaurant/ar/1440x900/dashboard: `artifacts/screenshots/052-restaurant-ar-1440x900-dashboard.png`
- restaurant/ar/1440x900/orders+toast: `artifacts/screenshots/053-restaurant-ar-1440x900-orders-toast.png`
- restaurant/ar/390x844/loading: `artifacts/screenshots/054-restaurant-ar-390x844-loading.png`
- restaurant/ar/1440x900/loading: `artifacts/screenshots/055-restaurant-ar-1440x900-loading.png`
- restaurant/ar/390x844/sidebar-scrim: `artifacts/screenshots/056-restaurant-ar-390x844-sidebar-open.png`
- restaurant/ar/390x844/sidebar-scrim: `artifacts/screenshots/057-restaurant-ar-390x844-sidebar-closed.png`
- restaurant/en/390x844/dashboard: `artifacts/screenshots/058-restaurant-en-390x844-dashboard.png`
- restaurant/en/390x844/orders+toast: `artifacts/screenshots/059-restaurant-en-390x844-orders-toast.png`
- restaurant/en/768x1024/dashboard: `artifacts/screenshots/060-restaurant-en-768x1024-dashboard.png`
- restaurant/en/1440x900/dashboard: `artifacts/screenshots/061-restaurant-en-1440x900-dashboard.png`
- restaurant/en/1440x900/orders+toast: `artifacts/screenshots/062-restaurant-en-1440x900-orders-toast.png`
- restaurant/en/390x844/loading: `artifacts/screenshots/063-restaurant-en-390x844-loading.png`
- restaurant/en/1440x900/loading: `artifacts/screenshots/064-restaurant-en-1440x900-loading.png`
- restaurant/en/390x844/sidebar-scrim: `artifacts/screenshots/065-restaurant-en-390x844-sidebar-open.png`
- restaurant/en/390x844/sidebar-scrim: `artifacts/screenshots/066-restaurant-en-390x844-sidebar-closed.png`
- restaurant-management/ar/390x844/orders+modal: `artifacts/screenshots/067-restaurant-management-ar-390x844-details-modal.png`
- restaurant-management/ar/390x844/orders+modal: `artifacts/screenshots/068-restaurant-management-ar-390x844-reject-modal.png`
- restaurant-management/ar/390x844/orders+modal: `artifacts/screenshots/069-restaurant-management-ar-390x844-sidebar-open.png`
- restaurant-management/ar/1440x900/orders+modal: `artifacts/screenshots/070-restaurant-management-ar-1440x900-details-modal.png`
- restaurant-management/ar/1440x900/orders+modal: `artifacts/screenshots/071-restaurant-management-ar-1440x900-reject-modal.png`
- admin/rtl/390x844/console: `artifacts/screenshots/072-admin-rtl-390x844-console.png`
- admin/rtl/768x1024/console: `artifacts/screenshots/073-admin-rtl-768x1024-console.png`
- admin/rtl/1440x900/console: `artifacts/screenshots/074-admin-rtl-1440x900-console.png`
- admin/rtl/390x844/users-filter: `artifacts/screenshots/075-admin-rtl-390x844-users.png`
- admin/rtl/390x844/users-filter: `artifacts/screenshots/076-admin-rtl-390x844-orders.png`
- admin/rtl/390x844/error-banner: `artifacts/screenshots/077-admin-rtl-390x844-error-banner.png`
- admin/rtl/390x844/loading: `artifacts/screenshots/078-admin-rtl-390x844-loading.png`
- admin/rtl/1440x900/users-filter: `artifacts/screenshots/079-admin-rtl-1440x900-users.png`
- admin/rtl/1440x900/users-filter: `artifacts/screenshots/080-admin-rtl-1440x900-orders.png`
- admin/rtl/1440x900/error-banner: `artifacts/screenshots/081-admin-rtl-1440x900-error-banner.png`
- admin/rtl/1440x900/loading: `artifacts/screenshots/082-admin-rtl-1440x900-loading.png`
- error-page/rtl/390x844/not-found: `artifacts/screenshots/083-error-page-rtl-390x844-not-found.png`
- error-page/rtl/390x844/global-error: `artifacts/screenshots/084-error-page-rtl-390x844-global-error.png`
- error-page/rtl/1440x900/not-found: `artifacts/screenshots/085-error-page-rtl-1440x900-not-found.png`
- error-page/rtl/1440x900/global-error: `artifacts/screenshots/086-error-page-rtl-1440x900-global-error.png`
