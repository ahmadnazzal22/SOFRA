from app.db.session import get_test_session_factory
from sqlalchemy import text
factory = get_test_session_factory()
s = factory()
try:
    rows = s.execute(text("""
        select i.name, b.name as branch, br.name as brand
        from items i
        join categories c on c.id = i.category_id
        join menus m on m.id = c.menu_id
        join branches b on b.id = m.branch_id
        join brands br on br.id = b.brand_id
        where i.name ilike '%برجر%' or i.name ilike '%burger%'
        limit 20
    """)).fetchall()
    print("burger items:", len(rows))
    for r in rows[:20]:
        print(" -", r[0], "|", r[1], "|", r[2])
    # also total approved items
    total = s.execute(text("select count(*) from items where is_active is true")).scalar()
    print("total active items:", total)
    # distinct item names sample
    names = [r[0] for r in s.execute(text("select distinct name from items limit 30")).fetchall()]
    print("sample item names:", names)
finally:
    s.close()
