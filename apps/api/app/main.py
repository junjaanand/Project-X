"""FastAPI application entrypoint for Project X."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1.auth import router as auth_router
from app.api.v1.catalog import router as catalog_router
from app.api.v1.health import router as health_router
from app.api.v1.inventory import router as inventory_router
from app.api.v1.invoices import credit_notes_router, invoices_router
from app.api.v1.kds import router as kds_router
from app.api.v1.orders import router as orders_router
from app.api.v1.parties import customers_router, suppliers_router
from app.api.v1.purchases import router as purchases_router
from app.api.v1.reports import router as reports_router
from app.api.v1.stores import router as stores_router
from app.api.v1.sync import router as sync_router
from app.api.v1.tables import router as tables_router
from app.api.v1.ws import router as ws_router
from app.core.config import get_settings
from app.core.db import dispose_engine
from app.core.logging import configure_logging
from app.core.sentry import init_sentry
from app.engine.errors import DomainError
from app.middleware.request_id import RequestIdLoggingMiddleware
from app.middleware.security import SecurityHeadersMiddleware
from app.modules.realtime_outbox import ensure_realtime_outbox_bridge


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    yield
    await dispose_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    settings.validate_production_safety()
    configure_logging(settings.log_level)
    init_sentry(settings)

    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        lifespan=lifespan,
    )
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(RequestIdLoggingMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-Store-ID",
            "X-Idempotency-Key",
            "X-Request-ID",
        ],
        expose_headers=["X-Request-ID", "Retry-After"],
    )

    @app.exception_handler(DomainError)
    async def domain_error_handler(_request: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.message, "code": exc.code, "details": exc.details},
        )

    ensure_realtime_outbox_bridge()
    app.include_router(health_router, prefix="/api/v1")
    app.include_router(auth_router, prefix="/api/v1")
    app.include_router(stores_router, prefix="/api/v1")
    app.include_router(catalog_router, prefix="/api/v1")
    app.include_router(inventory_router, prefix="/api/v1")
    app.include_router(orders_router, prefix="/api/v1")
    app.include_router(tables_router, prefix="/api/v1")
    app.include_router(kds_router, prefix="/api/v1")
    app.include_router(invoices_router, prefix="/api/v1")
    app.include_router(credit_notes_router, prefix="/api/v1")
    app.include_router(sync_router, prefix="/api/v1")
    app.include_router(ws_router, prefix="/api/v1")
    app.include_router(customers_router, prefix="/api/v1")
    app.include_router(suppliers_router, prefix="/api/v1")
    app.include_router(purchases_router, prefix="/api/v1")
    app.include_router(reports_router, prefix="/api/v1")
    return app


app = create_app()
