from app.db.session import get_test_session_factory
factory = get_test_session_factory()
s = factory()
try:
    print("search_path:", s.exec_driver_sql("show search_path").scalar())
    for t in ["branches", "brands"]:
        try:
            print(t + ".brand_id count:", s.exec_driver_sql(f"select count(*) from {t} where brand_id is not null").scalar())
        except Exception as ex:
            print(t, "ERR:", str(ex)[:120])
finally:
    s.close()
