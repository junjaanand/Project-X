"""Day 12 analytics & Owner Dashboard report endpoints (RBAC: owner full, manager no cost)."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.core.deps import StoreContext, require_roles
from app.engine.analytics_service import compute_dashboard_report
from app.schemas.reports import DashboardReportResponse

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("/dashboard", response_model=DashboardReportResponse)
async def get_dashboard_report(
    ctx: Annotated[StoreContext, Depends(require_roles("owner", "manager"))],
    target_date: Annotated[date | None, Query()] = None,
) -> DashboardReportResponse:
    return await compute_dashboard_report(
        ctx.session,
        store_id=ctx.store_id,
        viewer_role=ctx.role,
        target_date=target_date,
    )
