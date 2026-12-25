from app.db.session import get_test_session_factory
from sqlalchemy import text
factory = get_test_session_factory()
s = factory()
try:
    for t in ["branches", "brands", "stores", "items", "branch_items"]:
        cols = [r[0] for r in s.execute(text(
            "select column_name from information_schema.columns where table_name=:t order by ordinal_position"
        ), {"t": t})]
        print(t, "->", cols)
finally:
    s.close()
