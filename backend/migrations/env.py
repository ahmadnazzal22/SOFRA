import os
from logging.config import fileConfig
from typing import Any

from alembic import context
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from app import models  # noqa: F401
from app.core.config import get_database_url
from app.db.base import Base

config = context.config
if config.config_file_name is not None:
    # Alembic runs in-process for the ephemeral test cluster. The default
    # ``disable_existing_loggers=True`` would permanently disable application
    # loggers imported during test collection (e.g. assistant_runtime), hiding
    # their records from caplog. Keep every existing logger enabled.
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _target_schema() -> str | None:
    """Optional schema for this project's own tables.

    The approved test database is shared with another application whose schema
    lives in ``public``. Setting ``SOFRA_DB_SCHEMA`` keeps this project in its
    own schema: migrations read and write their own ``alembic_version`` there
    instead of inheriting the other application's revision, and ``public`` is
    left untouched. Unset (the default) keeps the historical behaviour.
    """

    raw = (os.getenv("SOFRA_DB_SCHEMA") or "").strip()
    return raw or None


def _configure(connection: Any | None = None, **options: Any) -> None:
    schema = _target_schema()
    base: dict[str, Any] = {
        "target_metadata": target_metadata,
        "include_object": include_object,
        "compare_type": True,
    }
    if schema:
        base["version_table_schema"] = schema
    if connection is None:
        context.configure(**base, **options)
    else:
        context.configure(connection=connection, **base, **options)


def include_object(
    object_: Any,
    name: str | None,
    type_: str,
    reflected: bool,
    compare_to: Any,
) -> bool:
    if type_ == "table" and reflected and name == "spatial_ref_sys":
        return False
    return True


def run_migrations_offline() -> None:
    _configure(
        url=get_database_url().render_as_string(hide_password=True),
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connection = config.attributes.get("connection")
    schema = _target_schema()
    if connection is not None:
        if schema:
            connection.execute(text(f'SET search_path TO "{schema}", public'))
            # Close the implicit transaction this SET opened so Alembic owns (and
            # commits) the migration transaction instead of rolling it back on
            # connection close.
            connection.commit()
        _configure(connection=connection)
        with context.begin_transaction():
            context.run_migrations()
        return

    connectable = create_engine(
        get_database_url(),
        poolclass=NullPool,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 5},
    )
    try:
        with connectable.connect() as connection:
            if schema:
                connection.execute(text(f'SET search_path TO "{schema}", public'))
                connection.commit()
            _configure(connection=connection)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
