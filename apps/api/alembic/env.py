"""Async Alembic environment configured for Project X."""

import asyncio
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from alembic import context
from app.core.config import get_settings, normalize_asyncpg_url
from app.models.base import Base
from app.models.billing import (  # noqa: F401
    CreditNote,
    CreditNoteLine,
    Invoice,
    InvoiceBlock,
    Payment,
)
from app.models.catalog import (  # noqa: F401
    Category,
    HsnRateMaster,
    Product,
    Recipe,
    RecipeItem,
    UnitConversion,
)
from app.models.foundation import (  # noqa: F401
    AuditLog,
    Device,
    RefreshToken,
    Store,
    StoreConfig,
    StoreMembership,
    User,
)
from app.models.inventory_orders import (  # noqa: F401
    Batch,
    Kot,
    KotItem,
    Order,
    OrderLine,
    OutboxEvent,
    StockBalance,
    StockLedger,
)
from app.models.onboarding_seed import (  # noqa: F401
    FloorTable,
    InvoiceCounter,
    TaxSlab,
    Unit,
)
from app.models.parties_purchases import (  # noqa: F401
    CreditLedger,
    Customer,
    Purchase,
    PurchaseLine,
    Supplier,
)

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _resolve_alembic_url() -> str:
    cli_url = config.get_main_option("sqlalchemy.url")
    if cli_url:
        return cli_url
    settings = get_settings()
    owner_url = settings.get_owner_database_url()
    if not owner_url:
        raise RuntimeError(
            "Database URL for Alembic is not configured. "
            "Set DEV_OWNER_DATABASE_URL or ALEMBIC_DATABASE_URL in apps/api/.env."
        )
    return owner_url


def run_migrations_offline() -> None:
    url = _resolve_alembic_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    raw_url = _resolve_alembic_url()
    clean_url, connect_args = normalize_asyncpg_url(raw_url)
    connectable = create_async_engine(
        clean_url,
        connect_args=connect_args,
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
