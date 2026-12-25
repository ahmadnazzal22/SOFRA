from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from app.models.identity import User, Role

engine = create_engine("postgresql+psycopg://sofra_test_user:SuperSecretTempPass123!@127.0.0.1:5432/sofra_test")
SessionLocal = sessionmaker(bind=engine)

with SessionLocal() as db:
    courier_role = db.scalar(select(Role).where(Role.key == "courier"))
    if courier_role:
        users = db.scalars(select(User).where(User.role_id == courier_role.id).limit(10)).all()
        for u in users:
            username = getattr(u, "username", None)
            print(f"User: id={u.id} username={username} phone={u.phone_e164} status={u.status}")
    else:
        print("No courier role found")
