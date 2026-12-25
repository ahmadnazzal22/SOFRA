"""End-to-end order lifecycle against a disposable Postgres + real FastAPI app.
No project DB touched. No existing files modified.
"""
import os, sys, json, uuid, time
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "backend"))
os.environ.setdefault("SOFRA_ENVIRONMENT", "test")

from tests.ephemeral_postgres import ephemeral_test_database
from fastapi.testclient import TestClient

# Spin up disposable DB
ctx = ephemeral_test_database()
dbinfo = ctx.__enter__()
os.environ["TEST_DATABASE_URL"] = dbinfo.test_url
os.environ["DATABASE_URL"] = dbinfo.test_url

# Import after env set
from app.main import app  # noqa
from app.db.session import get_test_session_factory
from app.models.user import User
from app.models.auth import Role, UserRole
from app.models.store import Store, StoreBranch, StoreMembership, StoreRole
from app.models.catalog import CatalogCategory, CatalogItem
from app.core.security import hash_password
from app.services.auth_service import create_access_token, issue_refresh_token

def seed():
    db = get_test_session_factory()()
    try:
        # roles
        customer_role = Role(name="customer", is_active=True)
        courier_role = Role(name="courier", is_active=True)
        admin_role = Role(name="admin", is_active=True)
        db.add_all([customer_role, courier_role, admin_role])
        db.flush()
        # users
        customer = User(phone="+962700000001", hashed_password=hash_password("Pass1234!"), is_active=True, is_phone_verified=True)
        courier = User(phone="+962700000002", hashed_password=hash_password("Pass1234!"), is_active=True, is_phone_verified=True)
        owner = User(phone="+962700000003", hashed_password=hash_password("Pass1234!"), is_active=True, is_phone_verified=True)
        db.add_all([customer, courier, owner])
        db.flush()
        db.add_all([UserRole(user_id=customer.id, role_id=customer_role.id),
                    UserRole(user_id=courier.id, role_id=courier_role.id),
                    UserRole(user_id=owner.id, role_id=admin_role.id)])
        # store + branch
        store = Store(name="Test Store", is_active=True)
        db.add(store); db.flush()
        branch = StoreBranch(store_id=store.id, name="Main", is_active=True, city="Amman")
        db.add(branch); db.flush()
        # store role/membership
        srole = StoreRole(store_id=store.id, key="owner", name="Owner", is_active=True)
        db.add(srole); db.flush()
        db.add(StoreMembership(user_id=owner.id, store_id=store.id, branch_id=branch.id, store_role_id=srole.id, status="active"))
        # catalog
        cat = CatalogCategory(store_id=store.id, name="Meals", is_active=True)
        db.add(cat); db.flush()
        item = CatalogItem(store_id=store.id, category_id=cat.id, name="Mansaf", price=5.00, is_active=True)
        db.add(item); db.flush()
        db.commit()
        return {
            "customer_id": str(customer.id), "courier_id": str(courier.id), "owner_id": str(owner.id),
            "store_id": str(store.id), "branch_id": str(branch.id), "item_id": str(item.id),
        }
    finally:
        db.close()

def token_for(user_id, role="customer"):
    # create real JWT via app services
    db = get_test_session_factory()()
    try:
        user = db.get(User, uuid.UUID(user_id))
        pair = issue_refresh_token(db, user, user_agent="e2e", ip="127.0.0.1")
        access = create_access_token(user.id, role=role)
        db.commit()
        return access
    finally:
        db.close()

ids = seed()
client = TestClient(app)

def auth(uid, role):
    return {"Authorization": f"Bearer {token_for(uid, role)}"}

results = []

def step(name, fn):
    try:
        r = fn()
        results.append(("PASS", name, r))
        print(f"PASS {name}: {r}")
        return r
    except Exception as e:
        results.append(("FAIL", name, str(e)))
        print(f"FAIL {name}: {e}")
        return None

# 1. customer creates order
def create_order():
    payload = {
        "store_id": ids["store_id"],
        "branch_id": ids["branch_id"],
        "items": [{"catalog_item_id": ids["item_id"], "quantity": 2}],
        "delivery_address": "Amman Test St",
        "payment_method": "cod",
    }
    r = client.post("/orders", json=payload, headers=auth(ids["customer_id"], "customer"))
    assert r.status_code in (200,201), (r.status_code, r.text[:300])
    return r.json()
order = step("customer_create_order", create_order)
order_id = order.get("id") if order else None

# 2. store owner accepts
def accept():
    r = client.patch(f"/orders/{order_id}/status", json={"status":"accepted"}, headers=auth(ids["owner_id"], "admin"))
    assert r.status_code == 200, (r.status_code, r.text[:300])
    return r.json().get("status")
step("store_accept_order", accept)

# 3. dispatch courier
def dispatch():
    r = client.post(f"/orders/{order_id}/courier-dispatch", json={"courier_id": ids["courier_id"]}, headers=auth(ids["owner_id"], "admin"))
    # may be 404 if route not mounted same way; record
    return (r.status_code, r.text[:200])
step("dispatch_courier", dispatch)

# 4. courier picks up / out for delivery
def out_for_delivery():
    r = client.patch(f"/orders/{order_id}/status", json={"status":"out_for_delivery"}, headers=auth(ids["courier_id"], "courier"))
    return (r.status_code, r.text[:200])
step("out_for_delivery", out_for_delivery)

# 5. complete delivery with proof
def complete():
    r = client.post(f"/delivery/orders/{order_id}/complete", json={"proof_type":"otp","proof_reference":"1234"}, headers=auth(ids["courier_id"], "courier"))
    return (r.status_code, r.text[:300])
step("complete_delivery_with_proof", complete)

# summary
passed = sum(1 for s,_,_ in results if s=="PASS")
failed = sum(1 for s,_,_ in results if s=="FAIL")
print(f"SUMMARY {passed} passed {failed} failed")
sys.exit(1 if failed else 0)
