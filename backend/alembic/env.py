import os
import sys
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

# Ensure backend/ is on sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.core.config import settings
from app.db.base import Base
import app.models.entities  # noqa: F401 - register all 15 models on Base.metadata

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


_NORMALIZED_SYNC_SCHEMES = frozenset(
    {
        "postgres",
        "postgresql",
        "postgres+asyncpg",
        "postgresql+asyncpg",
        "postgres+psycopg2",
        "postgresql+psycopg2",
    }
)


def get_sync_url() -> str:
    env_url = (os.getenv("DATABASE_URL") or "").strip()
    if env_url:
        scheme, sep, rest = env_url.partition("://")
        if sep and scheme.lower() in _NORMALIZED_SYNC_SCHEMES:
            return f"postgresql+psycopg2://{rest}"
        return env_url
    return settings.DATABASE_URL_SYNC


def run_migrations_offline() -> None:
    url = get_sync_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = get_sync_url()
    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
