import json
import urllib.request
import urllib.error
import sys
from datetime import datetime, timezone

sys.path.insert(0, "C:/dev/SOFRA/backend")

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.models.identity import User, Role
from app.models.courier import CourierProfile
from app.services.password import hash_password

engine = create_engine("postgresql+psycopg://sofra_test_user:SuperSecretTempPass123!@127.0.0.1:5432/sofra_test")
SessionLocal = sessionmaker(bind=engine)

COURIER_USERNAME = "sofra.test.courier"
COURIER_PHONE = "+962790000999"
COURIER_PASSWORD = "CorrectHorseBatteryStaple12"

with SessionLocal() as db:
    courier_role = db.scalar(select(Role).where(Role.key == "courier"))
    assert courier_role is not None, "courier role not found"
    
    existing = db.scalar(select(User).where(User.username == COURIER_USERNAME))
    if existing is None:
        user = User(
            phone_e164=COURIER_PHONE,
            password_hash=hash_password(COURIER_PASSWORD),
            role_id=courier_role.id,
            status="active",
            phone_verified_at=datetime.now(timezone.utc),
            username=COURIER_USERNAME,
            full_name="Test Courier",
        )
        db.add(user)
        db.flush()
        db.add(CourierProfile(user_id=user.id, availability="offline", wallet_blocked=False))
        db.commit()
        print(f"Courier created: {user.id}")
    else:
        print(f"Courier already exists: {existing.id}")
