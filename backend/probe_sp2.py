from app.db.session import get_test_session_factory
from sqlalchemy import text
factory = get_test_session_factory()
s = factory()
try:
    try:
        r = s.execute(text("select brand_id from sofra_core.branches limit 1")).scalar()
        print("sofra_core.branches.brand_id ->", r)
    except Exception as ex:
        print("sofra_core.branches brand_id ERR:", str(ex)[:120])
    try:
        r = s.execute(text("select * from sofra_core.branches limit 1")).fetchone()
        print("sofra_core.branches cols:", list(r._mapping.keys()) if r else "empty")
    except Exception as ex:
        print("ERR:", str(ex)[:120])
finally:
    s.close()
