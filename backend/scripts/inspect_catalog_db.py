"""Read-only catalog inspection for sofra_test (diagnostic)."""

from __future__ import annotations

import os

import psycopg

DSN = os.environ.get(
    "SOFRA_INSPECT_DSN",
    "postgresql://sofra:local-dev-only-not-a-secret@127.0.0.1:5432/sofra_test",
)

QUERIES = [
    ("brands", "select count(*) from brands"),
    ("branches", "select count(*) from branches"),
    ("menus", "select count(*) from menus"),
    ("categories", "select count(*) from categories"),
    ("items", "select count(*) from items"),
    ("branch_items", "select count(*) from branch_items"),
    (
        "shawarma-name",
        "select i.name from items i where i.name ilike '%شاورما%' or i.name ilike '%شورما%' limit 20",
    ),
    (
        "shawarma-desc",
        "select i.name from items i where i.description ilike '%شاور%' limit 20",
    ),
    (
        "pizza-name",
        "select i.name from items i where i.name ilike '%بيتزا%' limit 20",
    ),
    (
        "margherita",
        "select i.name, i.description from items i where i.name ilike '%مارغريت%' or i.description ilike '%مارغريت%' limit 20",
    ),
    (
        "pizza-desc-sample",
        "select i.name, left(i.description, 120) from items i where i.description ilike '%بيتزا%' limit 10",
    ),
]

with psycopg.connect(DSN) as conn:
    with conn.cursor() as cur:
        for label, sql in QUERIES:
            try:
                cur.execute(sql)
                rows = cur.fetchall()
            except Exception as exc:  # noqa: BLE001 - diagnostic
                print(f"== {label}: ERROR {exc}")
                conn.rollback()
                continue
            print(f"== {label} ({len(rows)})")
            for row in rows[:20]:
                print("   ", row)
