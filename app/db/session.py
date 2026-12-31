"""
Async SQLAlchemy engine and session factory.

Usage in route handlers via dependency injection:
    async def my_route(db: AsyncSession = Depends(get_db)):
        ...

Usage in services (passed from route handler):
    await lead_service.create(db, payload)
"""

from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import get_settings

settings = get_settings()

# ── Engine (module-level singleton) ─────────────────────────────────────────

engine: AsyncEngine = create_async_engine(
    settings.database_url_str,
    pool_size=settings.db_pool_size,
    max_overflow=settings.db_max_overflow,
    pool_timeout=settings.db_pool_timeout,
    pool_recycle=settings.db_pool_recycle,
    echo=settings.debug,  # logs SQL in dev, silent in prod
    future=True,
)

# ── Session factory ──────────────────────────────────────────────────────────

AsyncSessionLocal: async_sessionmaker[AsyncSession] = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,  # objects usable after commit without re-fetch
    autocommit=False,
    autoflush=False,
)


# ── FastAPI dependency ───────────────────────────────────────────────────────

async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    Yields a database session per request.
    Commits on success, rolls back on any exception.
    Always closes the session.
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()
