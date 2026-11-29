"""Alembic environment for the Safari Onboarding relational schema.

Migrations use synchronous SQLAlchemy URLs because Alembic's migration context
is synchronous. The application continues to use its async engine unchanged.
"""

from __future__ import annotations

import os
from logging.config import fileConfig

from sqlalchemy import engine_from_config, pool

# Import every model module before reading metadata. Admin models extend the
# shared Base declared in state_schema.
import app.admin_models  # noqa: F401
import app.proposal_models  # noqa: F401
import app.catalog_models  # noqa: F401
import app.website_models  # noqa: F401
import app.map_models  # noqa: F401
import app.story_models  # noqa: F401
from alembic import context
from app.state_schema import Base

config = context.config
if config.config_file_name is not None and config.attributes.get("configure_logger", True):
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _sync_database_url(url: str) -> str:
    """Translate an app async URL into the synchronous URL Alembic requires."""
    if url.startswith("sqlite+aiosqlite://"):
        return "sqlite://" + url.removeprefix("sqlite+aiosqlite://")
    if url.startswith("postgresql+asyncpg://"):
        return "postgresql+psycopg://" + url.removeprefix("postgresql+asyncpg://")
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url.removeprefix("postgres://")
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url.removeprefix("postgresql://")
    return url


def _database_url() -> str:
    """Resolve `-x db_url=...`, an explicit config URL, then DATABASE_URL."""
    configured = context.get_x_argument(as_dictionary=True).get("db_url")
    if configured:
        return _sync_database_url(configured)

    config_url = config.get_main_option("sqlalchemy.url")
    # The checked-in value is only a local fallback. A caller-set config URL
    # (used by tests and automation) must take precedence over DATABASE_URL.
    if config_url != "sqlite:///safari_cases.db":
        return _sync_database_url(config_url)
    return _sync_database_url(os.environ.get("DATABASE_URL") or config_url)


def run_migrations_offline() -> None:
    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
        render_as_batch=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = _database_url()
    connectable = engine_from_config(configuration, prefix="sqlalchemy.", poolclass=pool.NullPool)

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            compare_server_default=True,
            render_as_batch=connection.dialect.name == "sqlite",
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
