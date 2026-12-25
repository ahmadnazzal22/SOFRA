import sys
sys.path.insert(0, "C:/dev/SOFRA/backend")
from app.api.routes.catalog import _expanded_search_terms, _search_terms
from app.services import arabic_search

print("search_terms:", _search_terms("برغر دجاج"))
print("expanded:", _expanded_search_terms("برغر دجاج"))
print("norm query:", arabic_search.normalize_arabic("برغر دجاج"))
for name in ["برغر", "برغر دجاج", "طبق جانبي"]:
    print(name, "->", arabic_search.normalize_arabic(name))
print("desc norm:", arabic_search.normalize_arabic("برغر دجاج"))
# primary term
toks = _expanded_search_terms("برغر دجاج")
print("primary:", toks[0] if toks else None)
print("primary in برغر:", toks[0] in arabic_search.normalize_arabic("برغر"))
