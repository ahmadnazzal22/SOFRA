import os
os.environ['SOFRA_ENVIRONMENT'] = 'test'
os.environ['SOFRA_ENABLE_TEST_CATALOG'] = '1'
os.environ['SOFRA_TEST_DATABASE_NAME'] = 'sofra_test'
os.environ['SOFRA_TEST_NEON_PROJECT_ID'] = 'shiny-haze-64305107'
os.environ['SOFRA_TEST_NEON_BRANCH_ID'] = 'br-dark-cloud-belnx5ue'
os.environ['SOFRA_DB_SCHEMA'] = 'sofra_core'
os.environ['SOFRA_MIGRATION_DATABASE'] = 'sofra_test'
os.environ['DATABASE_URL'] = 'postgresql://sofra_test_owner:test@ep-dark-cloud-belnx5ue.us-east-1.aws.neon.tech/sofra_test?sslmode=require'
os.environ['TEST_DATABASE_URL'] = 'postgresql://sofra_test_owner:test@ep-dark-cloud-belnx5ue.us-east-1.aws.neon.tech/sofra_test?sslmode=require'

from sqlalchemy import create_engine, text
from app.core.config import get_test_database_url

url = get_test_database_url()
print('URL:', str(url).replace(url.password or '', '***'))

engine = create_engine(url, pool_pre_ping=True, connect_args={'connect_timeout': 10})
with engine.connect() as conn:
    result = conn.execute(text('SELECT current_database(), current_user, current_schema()'))
    print('DB info:', result.fetchone())
    
    # Check if tables exist
    result = conn.execute(text("SELECT table_name FROM information_schema.tables WHERE table_schema = 'sofra_core' ORDER BY table_name"))
    tables = [row[0] for row in result.fetchall()]
    print('Tables in sofra_core:', tables)