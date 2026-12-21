"""Async SQLAlchemy engine, session factory, and pooler-safe RLS tenant context helpers."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import get_settings, normalize_asyncpg_url

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def create_engine_from_url(raw_url: str) -> AsyncEngine:
    clean_url, connect_args = normalize_asyncpg_url(raw_url)
    return create_async_engine(
        clean_url,
        connect_args=connect_args,
        pool_pre_ping=True,
        pool_recycle=300,
        pool_size=10,
        max_overflow=20,
        pool_timeout=120,
    )


def get_engine() -> AsyncEngine | None:
    global _engine
    if _engine is None:
        settings = get_settings()
        runtime_url = settings.get_runtime_database_url()
        if runtime_url:
            _engine = create_engine_from_url(runtime_url)
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession] | None:
    global _session_factory
    if _session_factory is None:
        engine = get_engine()
        if engine is not None:
            _session_factory = async_sessionmaker(
                bind=engine,
                expire_on_commit=False,
                autoflush=False,
            )
    return _session_factory


async def dispose_engine() -> None:
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None


async def set_tenant_context(
    session: AsyncSession,
    *,
    store_id: UUID | str | None = None,
    user_id: UUID | str | None = None,
) -> None:
    """Bind tenant/user context transaction-locally via set_config(..., true).

    Safe behind connection poolers (Neon PgBouncer / Supabase) because settings reset on
    COMMIT or ROLLBACK. Empty strings are coerced to NULL by RLS expressions.
    """
    store_val = str(store_id) if store_id is not None else ""
    user_val = str(user_id) if user_id is not None else ""
    await session.execute(
        text(
            "SELECT "
            "set_config('app.current_store_id', :store_id, true), "
            "set_config('app.current_user_id', :user_id, true)"
        ),
        {"store_id": store_val, "user_id": user_val},
    )


@asynccontextmanager
async def tenant_transaction(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    store_id: UUID | str | None = None,
    user_id: UUID | str | None = None,
) -> AsyncIterator[AsyncSession]:
    """Open a DB transaction with RLS context bound before any query executes."""
    async with session_factory() as session:
        async with session.begin():
            await set_tenant_context(session, store_id=store_id, user_id=user_id)
            yield session
