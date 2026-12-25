from app.db.session import get_test_session_factory
from app.api.routes.catalog import search_public_catalog
from sqlalchemy.exc import ProgrammingError
factory = get_test_session_factory()
s = factory()
try:
    r = search_public_catalog(q='برجر', session=s, latitude=None, longitude=None, radius_m=15000, limit=12, city=None, district=None, browse=False, max_price=None, price_currency=None)
    print('SUCCESS - results count:', len(r.results))
    for it in r.results[:8]:
        print(' -', it.item_name, '|', it.price, it.currency, '|', it.brand_name, '|', it.branch_name)
except ProgrammingError as ex:
    print('ProgrammingError:', str(ex)[:400])
except Exception as ex:
    import traceback; traceback.print_exc()
finally:
    s.close()
