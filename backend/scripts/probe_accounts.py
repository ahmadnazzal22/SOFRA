import os
os.environ["SOFRA_ENVIRONMENT"] = "test"
import sys
sys.path.insert(0, "C:\dev\SOFRA\backend")
from app.db.session import create_test_database_engine
from sqlalchemy import text

engine = create_test_database_engine()
with engine.connect() as conn:
    # Check admin user
    row = conn.execute(text("SELECT id, phone_e164, username, status, phone_verified_at FROM users WHERE phone_e164 = '+962790000101'")).fetchone()
    print("Admin user:", row)
    if row:
        uid = row[0]
        # Check MFA credential
        cred = conn.execute(text("SELECT user_id, failed_attempts, blocked_until FROM admin_mfa_credentials WHERE user_id = :uid"), {"uid": uid}).fetchone()
        print("MFA credential:", cred)
    # Check courier
    courier = conn.execute(text("SELECT phone_e164, username, role_id FROM users WHERE phone_e164 = '+962790000102'")).fetchone()
    print("Courier user:", courier)
    # Check restaurant
    rest = conn.execute(text("SELECT phone_e164, username, role_id FROM users WHERE phone_e164 = '+962790000103'")).fetchone()
    print("Restaurant user:", rest)
engine.dispose()