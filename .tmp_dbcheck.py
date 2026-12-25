from sqlalchemy import create_engine, text
url='postgresql+psycopg://sofra:local-dev-only-not-a-secret@127.0.0.1:5432/sofra_test?options=-csearch_path%3Dsofra_core%2Cpublic'
e=create_engine(url, connect_args={'connect_timeout':5})
with e.connect() as c:
    print('db:', c.execute(text('select current_database()')).scalar())
    schemas = c.execute(text("select schema_name from information_schema.schemata where schema_name in ('sofra_core','public') order by schema_name")).scalars().all()
    print('schemas:', schemas)
    if c.execute(text("select to_regclass('sofra_core.users')")).scalar():
        print('users count:', c.execute(text('select count(*) from sofra_core.users')).scalar())
    else:
        print('sofra_core.users MISSING')
e.dispose()
print('CONNECTED_OK')