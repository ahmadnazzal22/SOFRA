import sys
import secrets
from datetime import datetime, timezone

sys.path.insert(0, "C:/dev/SOFRA/backend")

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.models.identity import User
from app.models.authentication import AdminMfaCredential
from app.services.mfa import generate_totp_secret, encrypt_totp_secret
from app.core.auth_settings import AuthSettings

engine = create_engine("postgresql+psycopg://sofra_test_user:SuperSecretTempPass123!@127.0.0.1:5432/sofra_test")
SessionLocal = sessionmaker(bind=engine)

with SessionLocal() as db:
    user = db.scalar(select(User).where(User.username == "sofra.test.admin"))
    assert user is not None, "admin not found"

    existing = db.scalar(
        select(AdminMfaCredential).where(AdminMfaCredential.user_id == user.id)
    )
    if existing is not None:
        print(f"MFA already enrolled for {user.id}")
    else:
        settings = AuthSettings.from_environment()
        secret = generate_totp_secret()
        encrypted = encrypt_totp_secret(secret, settings.mfa_encryption_key)
        cred = AdminMfaCredential(
            user_id=user.id,
            encrypted_secret=encrypted,
            enabled_at=datetime.now(timezone.utc),
        )
        db.add(cred)
        db.commit()
        print(f"MFA enrolled for admin {user.id}")
