import sys
from datetime import datetime, timezone

sys.path.insert(0, "C:/dev/SOFRA/backend")

from argon2 import PasswordHasher
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.models.identity import User, Role

engine = create_engine("postgresql+psycopg://sofra_test_user:SuperSecretTempPass123!@127.0.0.1:5432/sofra_test")
SessionLocal = sessionmaker(bind=engine)

ph = PasswordHasher()

with SessionLocal() as db:
    role = db.scalar(select(Role).where(Role.key == "admin"))
    assert role is not None, "admin role must be seeded"

    username = "sofra.test.admin"
    phone = "+962790000111"
    password = "CorrectHorseBatteryStaple12"

    user = db.scalar(select(User).where(User.username == username))
    if user is None:
        user = db.scalar(select(User).where(User.phone_e164 == phone))

    if user is not None:
        print(f"User exists: {user.id}, username={user.username}")
        user.password_hash = ph.hash(password)
        user.role_id = role.id
        user.status = "active"
        user.phone_verified_at = datetime.now(timezone.utc)
        user.username = username
        user.full_name = "Admin Test"
        db.commit()
        print(f"Updated admin: {user.id}")
    else:
        user = User(
            phone_e164=phone,
            password_hash=ph.hash(password),
            role_id=role.id,
            status="active",
            phone_verified_at=datetime.now(timezone.utc),
            username=username,
            full_name="Admin Test",
        )
        db.add(user)
        db.commit()
        print(f"Created admin: {user.id}")
