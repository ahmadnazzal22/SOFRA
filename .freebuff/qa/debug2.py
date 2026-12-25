import sys
sys.path.insert(0, "C:/dev/SOFRA/backend")
sys.path.insert(0, "C:/dev/SOFRA/backend/tests")
from test_catalog_search_ranking import _row, _search
rows = [
    _row(item_name="برغر", description="", is_available=True),
    _row(item_name="برغر دجاج", description="", is_available=True),
    _row(item_name="طبق جانبي", description="برغر دجاج", is_available=True),
]
print(_search("برغر دجاج", rows, limit=5))
