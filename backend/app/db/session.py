from collections.abc import AsyncGenerator

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.core.config import settings


def engine_args_for(url: str) -> dict:
    """Driver options for SQLite development and PostgreSQL production."""
    if "sqlite" in url:
        # SQLite-specific connection parameters for async concurrency
        return {"connect_args": {"check_same_thread": False}}
    # Serverless Postgres (Neon) suspends idle computes and drops their connections:
    # test each pooled connection before use and retire old ones.
    return {"pool_pre_ping": True, "pool_recycle": 300}


engine_args = engine_args_for(settings.DATABASE_URL)

engine = create_async_engine(
    settings.DATABASE_URL,
    echo=(settings.ENVIRONMENT == "development" and settings.LOG_LEVEL == "DEBUG"),
    future=True,
    **engine_args,
)


def enable_sqlite_foreign_keys(target_engine) -> None:
    """Enable SQLite FK enforcement for every connection from this engine."""
    if target_engine.dialect.name != "sqlite":
        return

    @event.listens_for(target_engine.sync_engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


enable_sqlite_foreign_keys(engine)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
)


class Base(DeclarativeBase):
    """Base declarative class for all SQLAlchemy 2.0 models."""

    pass


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Dependency that yields a database session per request."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()
