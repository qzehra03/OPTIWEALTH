import os
from collections.abc import AsyncGenerator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from dotenv import load_dotenv

load_dotenv()

from models import Base

DATABASE_URL: str = os.getenv(
    "DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/optiwealth",
)

# Convert standard postgresql:// to postgresql+asyncpg:// for async compatibility
if DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://", 1)

engine: AsyncEngine = create_async_engine(
    DATABASE_URL,
    pool_size=10,
    max_overflow=20,
    pool_pre_ping=True,
    pool_recycle=3600,
    echo=os.getenv("SQL_ECHO", "false").lower() == "true",
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
    autocommit=False,
)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency that yields a transactional async database session."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def _migrate_users_password_hash(conn) -> None:
    """Idempotently ensure the `password_hash` column exists on `users`.

    The previous implementation inspected the table, then conditionally ran
    ALTER TABLE from Python (check-then-act). That is not atomic: if two app
    instances/workers call init_db() at the same time on startup, both can
    see "column missing" before either one adds it, and the loser crashes
    with "column already exists".

    `ADD COLUMN IF NOT EXISTS` moves the same check into a single statement
    that PostgreSQL evaluates under the ACCESS EXCLUSIVE lock it already
    takes for any ALTER TABLE. Concurrent callers simply queue on that lock
    instead of racing each other, and a caller that loses the queue sees a
    no-op instead of an error.
    """
    await conn.execute(
        text(
            "ALTER TABLE IF EXISTS users "
            "ADD COLUMN IF NOT EXISTS password_hash VARCHAR(255)"
        )
    )


async def init_db() -> None:
    """Create all tables — intended for local/dev bootstrap."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await _migrate_users_password_hash(conn)


async def close_db() -> None:
    """Dispose of the connection pool on application shutdown."""
    await engine.dispose()


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """Standalone session context for scripts and background tasks."""
    async with AsyncSessionLocal() as session:
        yield session
