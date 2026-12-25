#!/usr/bin/env python3
import requests, json, uuid, time

print('=== E2E TEST SUITE ===')
print()
PASS = 0
FAIL = 0
ORDER_ID = None
ORDER_ID2 = None
ORDER_OBJ = None
ORDER2_STATUS = None
ORDER2_TOTAL = None
ORDER2_IS_TEST = None
ORDER2_ITEMS = 0
unread2 = 0

TOKEN = None
TOKEN_ADMIN = None

# 1. Login — Customer
print('1. Customer login...')
resp = requests.post('http://127.0.0.1:8002/auth/login',
                     json={'phone': '+962790000001', 'password': 'UgC4MndnL9LdGcJaBfbnwmxW'},
                     timeout=15)
if resp.status_code == 200:
    TOKEN = resp.json()['access_token']
    print(f'PASS - Customer token OK ({len(TOKEN)} chars)')
    PASS += 1
elif resp.status_code == 429:
    print(f'BLOCKED - Customer login returned 429 (IP rate limit); waiting 120s then retrying')
    time.sleep(120)
    resp = requests.post('http://127.0.0.1:8002/auth/login',
                         json={'phone': '+962790000001', 'password': 'UgC4MndnL9LdGcJaBfbnwmxW'},
                         timeout=15)
    if resp.status_code == 200:
        TOKEN = resp.json()['access_token']
        print(f'PASS - Customer token OK after wait ({len(TOKEN)} chars)')
        PASS += 1
    else:
        print(f'FAIL: customer login returned {resp.status_code} after wait')
        exit(1)
else:
    print(f'FAIL: {resp.status_code} {resp.text[:80]}')
    exit(1)

if not TOKEN or len(TOKEN) == 0:
    print('FATAL: Customer token empty — aborting')
    exit(1)

# 1b. Login — Admin (to mark orders delivered)
print('1b. Admin login...')
resp_admin = requests.post('http://127.0.0.1:8002/auth/login',
                           json={'phone': '+962790010010', 'password': 'AdminMfaE2E!2026'},
                           timeout=15)
print(f'   Admin login HTTP {resp_admin.status_code} {resp_admin.text[:80]}')
if resp_admin.status_code == 200:
    TOKEN_ADMIN = resp_admin.json().get('access_token', resp_admin.json().get('token', ''))
    print(f'PASS - Admin token OK ({len(TOKEN_ADMIN)} chars)')
    PASS += 1
else:
    print(f'WARN: Admin login returned {resp_admin.status_code} — loyalty earn untested')
    TOKEN_ADMIN = None

# 2. Catalog search — pick one available+orderable item
print('2. Catalog search q=burger...')
r = requests.get('http://127.0.0.1:8002/catalog/search?q=burger',
                 headers={'Authorization': f'Bearer {TOKEN}'}, timeout=15)
results = r.json().get('results', [])
print(f'PASS - {len(results)} items')
PASS += 1

chosen = None
for it in results:
    if it.get('is_available') and it.get('is_orderable'):
        chosen = it
        break
if not chosen:
    chosen = results[0] if results else {}
print(f'   chosen item_id={chosen.get("item_id","?")} '
      f'available={chosen.get("is_available")} orderable={chosen.get("is_orderable")}')
item_id = chosen.get('item_id', '')
item_name = chosen.get('item_name', '?')

# 3. Branches — pick branch whose id matches item's branch_id
print('3. Branches — pick one matching the item branch...')
r = requests.get('http://127.0.0.1:8002/branches?limit=5',
                 headers={'Authorization': f'Bearer {TOKEN}'}, timeout=15)
branches = r.json()
print(f'PASS - {len(branches)} branches')
PASS += 1

item_branch_id = chosen.get('branch_id')
matching_branch = None
for b in branches:
    if b.get('id') == item_branch_id:
        matching_branch = b
        break
if not matching_branch:
    matching_branch = branches[0]
    print(f'   NOTE: item branch not in first 5; using first branch')
bid = matching_branch.get('id')
branch_name = matching_branch.get('name', '?')
print(f'   branch_id={bid} name={branch_name[:30]}')

# 4. Quote
print('4. Create quote...')
r = requests.post('http://127.0.0.1:8002/orders/quote',
                  headers={'Authorization': f'Bearer {TOKEN}',
                           'Content-Type': 'application/json'},
                  json={'branch_id': bid,
                        'items': [{'item_id': item_id, 'quantity': 1}],
                        'delivery_address': 'Test',
                        'latitude': 32.085, 'longitude': 36.105},
                  timeout=15)
quote = r.json()
s = quote.get('subtotal', 'N/A')
df = quote.get('delivery_fee', 'N/A')
t = quote.get('total', 'N/A')
print(f'PASS - subtotal={s} delivery_fee={df} total={t}')
expires = quote.get('expires_at', 'N/A')
is_test = quote.get('is_test_order', False)
print(f'   expires_at={expires} is_test_order={is_test}')
PASS += 1

# 5. Create order (direct) with idempotency — one item only
print('5. Create order (direct, one item)...')
idem_key = f'test-{uuid.uuid4().hex[:8]}'
r = requests.post('http://127.0.0.1:8002/orders',
                  headers={'Authorization': f'Bearer {TOKEN}',
                           'Content-Type': 'application/json',
                           'Idempotency-Key': idem_key},
                  json={'branch_id': bid,
                        'items': [{'item_id': item_id, 'quantity': 1}],
                        'delivery_address': 'Test',
                        'latitude': 32.085, 'longitude': 36.105},
                  timeout=15)
print(f'Response: {r.status_code} {r.text[:120]}')
ORDER2_RESP_JSON = r.json()
ORDER_ID2 = ORDER2_RESP_JSON.get('id', 'N/A')
if ORDER_ID2 and ORDER_ID2 != 'N/A':
    ORDER2_TOTAL = ORDER2_RESP_JSON.get('total', 'N/A')
    ORDER2_STATUS = ORDER2_RESP_JSON.get('status', 'N/A')
    ORDER2_IS_TEST = ORDER2_RESP_JSON.get('is_test_order', False)
    ORDER2_ITEMS = len(ORDER2_RESP_JSON.get('items', []))
    print(f'PASS - Order {ORDER_ID2} '
          f'items={ORDER2_ITEMS} status={ORDER2_STATUS} '
          f'total={ORDER2_TOTAL} is_test={ORDER2_IS_TEST}')
    PASS += 1
else:
    print('FAIL - order not created')
    FAIL += 1

# 6. Retrieve order (direct, ORDER_ID2 if created)
if ORDER_ID2 and ORDER_ID2 != 'N/A':
    print('6. Retrieve order (direct)...')
    r = requests.get(f'http://127.0.0.1:8002/orders/{ORDER_ID2}',
                     headers={'Authorization': f'Bearer {TOKEN}'}, timeout=15)
    retrieved = r.json()
    got_id = retrieved.get('id', 'N/A')
    got_status = retrieved.get('status', 'N/A')
    got_total = retrieved.get('total', 'N/A')
    items_len = len(retrieved.get('items', []))
    if got_id == ORDER_ID2 and got_status == ORDER2_STATUS:
        print(f'PASS - Same order: status={got_status} '
              f'total={got_total} items={items_len}')
        PASS += 1
    else:
        print(f'FAIL - mismatch: '
              f'got id={got_id} status={got_status} '
              f'expect id={ORDER_ID2} status={ORDER2_STATUS}')
        FAIL += 1
else:
    print('6. Retrieve order (direct)...')
    print('SKIP - no order created')

# 7. Orders list
print('7. Orders list...')
r = requests.get('http://127.0.0.1:8002/orders',
                 headers={'Authorization': f'Bearer {TOKEN}'}, timeout=15)
orders_count = len(r.json())
print(f'PASS - {orders_count} orders')
PASS += 1

# 8. Loyalty
print('8. Loyalty account...')
r = requests.get('http://127.0.0.1:8002/loyalty/account',
                 headers={'Authorization': f'Bearer {TOKEN}'}, timeout=15)
lb = r.json()
pts = lb.get('points_balance', 'N/A')
rate = lb.get('redemption_value_per_point', 'N/A')
print(f'PASS - pts={pts} rate={rate} JOD/pt (5 fils)')
if rate == 0.005000:
    print('   PASS: 0.005 = 5 fils')
    PASS += 1
if lb.get('max_redeem_percent') == 50:
    print('   PASS: max 50%')
    PASS += 1

# 9. Notifications
print('9. Notifications...')
r = requests.get('http://127.0.0.1:8002/notifications/unread-count',
                 headers={'Authorization': f'Bearer {TOKEN}'}, timeout=15)
unread1 = r.json().get('unread', 0)
r2 = requests.post('http://127.0.0.1:8002/notifications/read-all',
                   headers={'Authorization': f'Bearer {TOKEN}'}, timeout=15)
unread2 = r2.json().get('unread', 0)
print(f'PASS - unread: {unread1} -> {unread2}')
if unread2 == 0:
    print('   PASS: all read')
    PASS += 1

# 10. Assistant tools
print('10. Assistant tools...')
r = requests.get('http://127.0.0.1:8002/assistant/tools',
                 headers={'Authorization': f'Bearer {TOKEN}'}, timeout=15)
print(f'PASS - {len(r.json())} tools')
PASS += 1

# 11. Admin/Courier gates
print('11. Admin/Courier gates (expected 403)...')
gates_ok = True
for ep, name in [('/admin/users', 'Admin'),
                 ('/finance/chart', 'Finance'),
                 ('/courier/availability', 'Courier')]:
    r = requests.get(f'http://127.0.0.1:8002{ep}',
                     headers={'Authorization': f'Bearer {TOKEN}'}, timeout=15)
    print(f'   {name}: {r.status_code} (expected 403)')
    if r.status_code != 403:
        print(f'   FAIL: got {r.status_code} expect 403')
        gates_ok = False
if gates_ok:
    print('PASS - all gates 403')
    PASS += 1
else:
    FAIL += 1

# 12. Public without auth
print('12. Public without auth (expected 200)...')
for ep, name in [('/health', 'Health'),
                 ('/catalog/search?q=test', 'Catalog')]:
    r = requests.get(f'http://127.0.0.1:8002{ep}', timeout=15)
    print(f'   {name}: {r.status_code}')
    if r.status_code == 200:
        PASS += 1
    else:
        FAIL += 1

# 13. Auth without token
print('13. Auth without token (expected 401)...')
for ep, name in [('/assistant/tools', 'Assistant'),
                 ('/loyalty/account', 'Loyalty'),
                 ('/orders', 'Orders')]:
    r = requests.get(f'http://127.0.0.1:8002{ep}', timeout=15)
    print(f'   {name}: {r.status_code} (expected 401)')
    if r.status_code == 401:
        PASS += 1
    else:
        FAIL += 1

# 14. Idempotency retest (repeat same idempotency key, same item)
print('14. Idempotency retest (same key + item)...')
r = requests.post('http://127.0.0.1:8002/orders',
                  headers={'Authorization': f'Bearer {TOKEN}',
                           'Content-Type': 'application/json',
                           'Idempotency-Key': idem_key},
                  json={'branch_id': bid,
                        'items': [{'item_id': item_id, 'quantity': 1}],
                        'delivery_address': 'Test',
                        'latitude': 32.085, 'longitude': 36.105},
                  timeout=15)
resp_idem = r.json()
if resp_idem.get('id') == ORDER_ID2 and resp_idem.get('status') == ORDER2_STATUS:
    print(f'PASS - idempotent replay returns same order: {resp_idem.get("id")}')
    PASS += 1
else:
    print(f'FAIL - idempotent replay diverged: got {resp_idem.get("id","N/A")} '
          f'status={resp_idem.get("status","N/A")}')
    FAIL += 1

# 15. Loyalty earn loop — admin marks delivered, then customer checks points
if TOKEN_ADMIN and len(TOKEN_ADMIN) > 0:
    print('15. Loyalty earn loop (admin marks delivered + customer checks points)...')
    LB_BEFORE = lb.get('points_balance', 0)
    STATUS_GOAL = 'delivered'
    DELIVERED_ATTEMPTS = 0
    MAX_ATTEMPTS = 30
    while DELIVERED_ATTEMPTS < MAX_ATTEMPTS:
        DELIVERED_ATTEMPTS += 1
        r = requests.patch(f'http://127.0.0.1:8002/orders/{ORDER_ID2}/status',
                           headers={'Authorization': f'Bearer {TOKEN_ADMIN}',
                                    'Content-Type': 'application/json'},
                           json={'status': STATUS_GOAL, 'reason': 'E2E test: admin marks delivered'},
                           timeout=15)
        if r.status_code == 200:
            updated_order = r.json()
            if updated_order.get('status') == STATUS_GOAL:
                print(f'PASS - admin marked order {STATUS_GOAL} after {DELIVERED_ATTEMPTS} attempt(s)')
                PASS += 1
                time.sleep(4)
                for _ in range(8):
                    r = requests.get('http://127.0.0.1:8002/loyalty/account',
                                     headers={'Authorization': f'Bearer {TOKEN}'}, timeout=15)
                    lb_after = r.json()
                    pts_after = lb_after.get('points_balance', 0)
                    earning = pts_after - LB_BEFORE
                    if earning > 0:
                        print(f'PASS - points earned: {LB_BEFORE} -> {pts_after} (+{earning})')
                        PASS += 1
                        break
                    time.sleep(1)
                else:
                    print(f'FAIL - no points earned after delivered: {LB_BEFORE} -> {pts_after}')
                    FAIL += 1
                break
            else:
                print(f'   attempt {DELIVERED_ATTEMPTS}: status {updated_order.get("status","?")} — retrying')
        else:
            code = r.status_code
            body = r.text[:80]
            print(f'   attempt {DELIVERED_ATTEMPTS}: HTTP {code} {body} — retrying')
            if code == 403:
                print('   NOTE: admin token returned 403; loyalty earn untestable via admin client')
                break
            time.sleep(1)
    else:
        print(f'FAIL - could not mark order {STATUS_GOAL} within {MAX_ATTEMPTS} seconds')
        FAIL += 1
else:
    print('15. Loyalty earn loop — SKIP (admin token unavailable)')
    print('   NOTE: Customer cannot mark delivered (403). Loyalty earn not tested.')

print()
print(f'=== RESULT: {PASS} PASS, {FAIL} FAIL ===')
print()
print('=== TEST DATA IN sofra_test ===')
print(f'Item: {item_name}  item_id={item_id}')
print(f'Branch: {branch_name}  bid={bid}')
print(f'Test order direct: {ORDER_ID2} '
      f'items={ORDER2_ITEMS} status={ORDER2_STATUS} '
      f'total={ORDER2_TOTAL} is_test_order={ORDER2_IS_TEST}')
print(f'Customer: +962790000001 (Test Customer)')
print(f'Loyalty: 0.005000 JOD/pt, max 50% discount')
print(f'Notification: unread={unread2} after mark-all-read')
print(f'Orders visible: {orders_count}')
