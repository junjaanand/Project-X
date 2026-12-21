"""Health endpoint verifying runtime API status, DB connectivity, and non-bypass RLS role."""

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core.db import get_session_factory

router = APIRouter(tags=["health"])


@router.get("/health")
async def health_check() -> JSONResponse:
    """Return service and Postgres RLS enforcement status."""
    session_factory = get_session_factory()
    if session_factory is None:
        return JSONResponse(
            status_code=200,
            content={
                "status": "ok",
                "service": "project-x-api",
                "db": "unconfigured",
                "db_role": None,
                "rls_enforced": False,
            },
        )

    try:
        async with session_factory() as session:
            result = await session.execute(
                text(
                    "SELECT current_user, "
                    "(SELECT rolbypassrls FROM pg_roles WHERE rolname = current_user) "
                    "AS bypass_rls"
                )
            )
            row = result.first()
            current_role = row[0] if row else None
            bypass_rls = bool(row[1]) if row and row[1] is not None else True
    except Exception as exc:
        return JSONResponse(
            status_code=503,
            content={
                "status": "degraded",
                "service": "project-x-api",
                "db": "unreachable",
                "error": type(exc).__name__,
                "rls_enforced": False,
            },
        )

    return JSONResponse(
        status_code=200,
        content={
            "status": "ok",
            "service": "project-x-api",
            "db": "ok",
            "db_role": current_role,
            "rls_enforced": not bypass_rls,
        },
    )
