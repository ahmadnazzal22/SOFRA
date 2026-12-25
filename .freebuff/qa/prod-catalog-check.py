"""Read-only check of production readiness in sofra_test only.

Counts branches by approval state. Never writes. Never invents data.
Run with TEST_DATABASE_URL pointing at sofra_test with
search_path=sofra_core,public.
"""

from __future__ import annotations

import os

from sqlalchemy import create_engine, text

url = os.environ["TEST_DATABASE_URL"]


def main() -> None:
    engine = create_engine(url, future=True)
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                """
                select
                  count(*) as total,
                  count(*) filter (where is_test_data) as test_data,
                  count(*) filter (where not is_test_data) as real_data,
                  count(*) filter (
                    where not is_test_data
                      and location is not null
                      and delivery_enabled
                  ) as publishable_candidates
                from sofra_core.branches
                """
            )
        ).mappings().one()
        print(dict(rows))
        # Approval state lives on the brand review flow; list real branches
        # that miss a location or have delivery off.
        missing = conn.execute(
            text(
                """
                select id, name, location is null as no_location,
                       delivery_enabled, is_test_data
                from sofra_core.branches
                where not is_test_data
                order by created_at desc
                limit 20
                """
            )
        ).fetchall()
        for row in missing:
            print(row)


if __name__ == "__main__":
    main()
