"""Verify every served price against an explicit price in the source file.

Read-only. For every catalog item this project serves, the check proves:

1. provenance — the staged ``source_raw`` text is byte-identical to the source
   file lines recorded for that item (nothing was retyped or merged);
2. the price — re-extracting the price from those same source lines with an
   independent regex yields exactly the price stored in ``branch_items``;
3. honesty — when those lines contain no explicit ``X دينار أردني`` price, the
   script reports it instead of inferring one from a neighbouring item.

A price is only "documented" when it is written in the item's own text. Nothing
here estimates, averages or carries a price over.
"""

from __future__ import annotations

import re
import sys
from decimal import Decimal
from pathlib import Path

from sqlalchemy import create_engine, text

from app.core.config import get_database_url

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SOURCE = PROJECT_ROOT / "DATA" / "قوائم_المطاعم_بدون_السعر_السابق_والموقع.md"

# Tolerates line wrapping inside the source ("**3.56 دينار\n أردني**") and a
# documented previous price ("**7.65 دينار أردني (السعر السابق: 8.50 دينار)**").
# The first match in the item's own text is the current price.
_PRICE = re.compile(r"\*\*\s*([0-9٠-٩]+(?:[.,][0-9٠-٩]+)?)\s*دينار\s+أردني")
_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")

_QUERY = """
SELECT
    items.name          AS item_name,
    branch_items.price  AS price,
    source_catalog_items.source_line,
    source_catalog_items.source_end_line,
    source_catalog_items.source_raw,
    source_catalog_items.price_parse_status
FROM items
JOIN branch_items ON branch_items.item_id = items.id
JOIN source_catalog_items ON source_catalog_items.id = items.source_item_id
ORDER BY source_catalog_items.source_line
"""


def main() -> int:
    if not SOURCE.is_file():
        print(f"source file missing: {SOURCE}", file=sys.stderr)
        return 2
    lines = SOURCE.read_text(encoding="utf-8").splitlines()
    engine = create_engine(get_database_url(), connect_args={"connect_timeout": 5})
    with engine.connect() as connection:
        rows = [dict(row) for row in connection.execute(text(_QUERY)).mappings()]

    provenance_mismatch: list[int] = []
    price_mismatch: list[tuple[str, str, str]] = []
    no_explicit_price: list[str] = []
    matched = 0

    for row in rows:
        start = int(row["source_line"]) - 1
        end = int(row["source_end_line"])
        slice_text = "\n".join(lines[start:end])
        raw = (row["source_raw"] or "").replace("\r\n", "\n")
        if slice_text.replace("\r\n", "\n") != raw:
            provenance_mismatch.append(int(row["source_line"]))
            continue
        found = _PRICE.findall(raw)
        if not found:
            no_explicit_price.append(str(row["item_name"]))
            continue
        source_price = Decimal(found[0].translate(_ARABIC_DIGITS).replace(",", "."))
        db_price = Decimal(str(row["price"]))
        if source_price == db_price:
            matched += 1
        else:
            price_mismatch.append((str(row["item_name"]), str(source_price), str(db_price)))

    print(f"source file            : {SOURCE.relative_to(PROJECT_ROOT)}")
    print(f"catalog rows checked   : {len(rows)}")
    print(f"provenance mismatches  : {len(provenance_mismatch)}")
    print(f"items with no explicit price in source : {len(no_explicit_price)}")
    print(f"prices identical to source text        : {matched}")
    print(f"price mismatches                       : {len(price_mismatch)}")
    for line in provenance_mismatch[:5]:
        print("  PROVENANCE MISMATCH at source line", line)
    for row in price_mismatch[:5]:
        print("  PRICE MISMATCH", row)
    for name in no_explicit_price[:5]:
        print("  NO EXPLICIT PRICE", name)

    ok = matched == len(rows) and not provenance_mismatch and not price_mismatch
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
