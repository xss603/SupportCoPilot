from typing import AsyncGenerator
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy import text
from app.core.config import settings
from app.db.base import Base

__all__ = [
    "Base",
    "engine",
    "async_session_factory",
    "AsyncSessionLocal",
    "get_engine",
    "get_async_session_factory",
    "get_db",
    "init_db",
]

_engine: AsyncEngine | None = None
_async_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_engine() -> AsyncEngine:
    global _engine
    if "engine" in globals():
        return globals()["engine"]
    if _engine is None:
        if not settings.DATABASE_URL:
            raise RuntimeError("DATABASE_URL must be configured before initializing SQLAlchemy engine.")
        _engine = create_async_engine(
            settings.DATABASE_URL,
            echo=settings.DEBUG,
            future=True,
            pool_pre_ping=True,
            pool_size=10,
            max_overflow=20,
        )
    return _engine


def get_async_session_factory() -> async_sessionmaker[AsyncSession]:
    global _async_session_factory
    if "async_session_factory" in globals():
        return globals()["async_session_factory"]
    if _async_session_factory is None:
        _async_session_factory = async_sessionmaker(
            bind=get_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
            autocommit=False,
            autoflush=False,
        )
    return _async_session_factory


def __getattr__(name: str):
    if name == "engine":
        eng = get_engine()
        globals()["engine"] = eng
        return eng
    if name in ("async_session_factory", "AsyncSessionLocal"):
        factory = get_async_session_factory()
        globals()["async_session_factory"] = factory
        globals()["AsyncSessionLocal"] = factory
        return factory
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    factory = get_async_session_factory()
    async with factory() as session:
        try:
            yield session
        finally:
            await session.close()


async def init_db() -> None:
    eng = get_engine()
    async with eng.begin() as conn:
        try:
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector;"))
            await conn.execute(text('CREATE EXTENSION IF NOT EXISTS "uuid-ossp";'))
        except Exception as e:
            print(f"Notice during extension creation: {e}")
        await conn.run_sync(Base.metadata.create_all)
