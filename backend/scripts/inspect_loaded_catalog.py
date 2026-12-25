"""Diagnostic: what did the catalog import actually create in sofra_test_kilo?"""

from __future__ import annotations

import psycopg

DSN = "postgresql://sofra:local-dev-only-not-a-secret@127.0.0.1:5432/sofra_test_kilo"

QUERIES = [
    ("brands", "select count(*), count(*) filter (where is_active) from brands"),
    ("brands test", "select name, review_status, is_active, is_test_data from brands limit 5"),
    ("branches", "select count(*), count(*) filter (where is_test_data), count(*) filter (where review_status='approved') from branches"),
    ("branch sample", "select name, review_status, is_test_data, test_data_retired, test_service_status from branches limit 5"),
    ("stores", "select count(*), count(*) filter (where is_active) from stores"),
    ("menus", "select count(*), count(*) filter (where is_active) from menus"),
    ("categories", "select count(*), count(*) filter (where is_active) from categories"),
    ("items", "select count(*), count(*) filter (where is_active) from items"),
    ("branch_items", "select count(*), count(*) filter (where is_available) from branch_items"),
    (
        "shawarma items",
        "select name, is_active from items where name ilike '%شاورما%' or name ilike '%شورما%' limit 10",
    ),
    (
        "margherita items",
        "select name from items where name ilike '%مارجريت%' or name ilike '%مارغريت%' limit 10",
    ),
    (
        "pizza items",
        "select count(*) from items where name ilike '%بيتزا%'",
    ),
    (
        "joined visibility",
        """
        select count(*)
        from items i
        join categories c on c.id = i.category_id
        join menus m on m.id = c.menu_id
        join branches b on b.id = m.branch_id
        join brands br on br.id = b.brand_id
        join stores s on s.id = b.store_id
        join branch_items bi on bi.item_id = i.id and bi.branch_id = b.id
        where i.is_active and c.is_active and m.is_active
          and b.review_status='approved' and br.review_status='approved'
          and br.is_active and s.is_active
          and b.is_test_data and br.is_test_data and not b.test_data_retired
        """,
    ),
]

with psycopg.connect(DSN) as conn:
    with conn.cursor() as cur:
        for label, sql in QUERIES:
            try:
                cur.execute(sql)
                print(f"== {label}: {cur.fetchall()}")
            except Exception as exc:  # noqa: BLE001
                print(f"== {label}: ERROR {exc}")
                conn.rollback()
