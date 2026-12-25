import os, sys
sys.path.insert(0, "C:/dev/SOFRA/backend")
os.environ.setdefault("SOFRA_ENVIRONMENT", "test")
os.environ.setdefault("TEST_DATABASE_URL", "postgresql+psycopg://sofra_test_user:SuperSecretTempPass123!@127.0.0.1:5432/sofra_test?options=-csearch_path%3Dsofra_core%2Cpublic")
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.api.routes.catalog import search_public_catalog

engine = create_engine(os.environ["TEST_DATABASE_URL"], pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine)
session = SessionLocal()
try:
    for q in [None, "حلويات", "حلو", "كنافة", "حلويات؟"]:
        try:
            r = search_public_catalog(q=q, session=session, latitude=None, longitude=None, radius_m=None, limit=5, city=None, district=None, browse=(q is None), max_price=None, price_currency="JOD")
            rows = r.results if hasattr(r, "results") else []
            print(f"q={q!r} count={len(rows)}")
            for row in rows[:5]:
                print("  ", getattr(row, "item_name", row), "|", getattr(row, "price", "?"), getattr(row, "currency", "?"))
        except Exception as e:
            print(f"q={q!r} error {type(e).__name__}: {e}")
            session.rollback()
finally:
    session.close()
