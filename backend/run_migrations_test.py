import os
os.environ["DATABASE_URL"] = "postgresql+psycopg://sofra:local-dev-only-not-a-secret@127.0.0.1:5432/sofra_test"

from alembic.config import Config
from alembic import command

alembic_cfg = Config("alembic.ini")
command.upgrade(alembic_cfg, "head")
print("Migrations applied successfully")