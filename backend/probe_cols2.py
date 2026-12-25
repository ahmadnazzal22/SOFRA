from app.db.session import get_test_session_factory
from sqlalchemy import text
factory = get_test_session_factory()
s = factory()
try:
    for sch in ["sofra_core", "public"]:
        try:
            cols = [r[0] for r in s.execute(text(
                "select column_name from information_schema.columns where table_schema=:s and table_name='branches' order by ordinal_position"
            ), {"s": sch})]
            print(sch + ".branches ->", cols)
        except Exception as ex:
            print(sch, "ERR", str(ex)[:120])
finally:
    s.close()
