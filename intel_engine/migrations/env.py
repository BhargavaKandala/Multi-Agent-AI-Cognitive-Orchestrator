"""Alembic environment.

Two deliberate choices:

  * The URL comes from the application's own config (`storage.db.DATABASE_URL`),
    never from alembic.ini. A migration must be incapable of running against a
    different database than the app.
  * `target_metadata` is the application's real metadata, so `alembic revision
    --autogenerate` diffs against the live schema in later sprints.
"""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from storage.db import DATABASE_URL
from storage.models import metadata

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

config.set_main_option("sqlalchemy.url", DATABASE_URL)
target_metadata = metadata


def include_object(obj, name, type_, reflected, compare_to):
    """Keep autogenerate to OUR tables only.

    The postgis/postgis image installs PostGIS *and* the tiger geocoder, which
    adds ~35 tables (`addr`, `county`, `zip_lookup`, `spatial_ref_sys`, …) that
    this application did not create and must not manage. Without this filter,
    `alembic revision --autogenerate` sees tables absent from `metadata` and
    helpfully proposes dropping them — which would destroy PostGIS.

    Reflected objects are kept only if the application declares them; objects
    coming from our own metadata always pass.
    """
    if type_ == "table" and reflected:
        return name in target_metadata.tables
    return True


def run_migrations_offline() -> None:
    """Emit SQL to stdout without connecting — used to review a migration."""
    context.configure(
        url=DATABASE_URL,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        include_object=include_object,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            # Catch column type drift as well as added/removed columns, so a
            # later sprint cannot silently diverge from models.py.
            compare_type=True,
            compare_server_default=True,
            include_object=include_object,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
