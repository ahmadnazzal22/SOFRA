from sqlalchemy import create_engine, text
# Try to connect as postgres superuser to grant schema usage
URL = "postgresql+psycopg://postgres:postgres@localhost:5432/sofra_test"
e = create_engine(URL, connect_args={"connect_timeout": 5})
try:
    with e.connect() as c:
        print("connected as postgres")
        # Check current privileges on sofra_core
        print("sofra_core exists:", c.execute(text("select 1 from pg_namespace where nspname='sofra_core'")).scalar())
        # Grant usage to sofra_test_user
        c.execute(text("GRANT USAGE ON SCHEMA sofra_core TO sofra_test_user"))
        c.execute(text("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA sofra_core TO sofra_test_user"))
        c.execute(text("ALTER DEFAULT PRIVILEGES IN SCHEMA sofra_core GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO sofra_test_user"))
        c.commit()
        print("GRANTS applied")
except Exception as ex:
    print("ERROR:", type(ex).__name__, str(ex)[:300])
finally:
    e.dispose()
