"""Kitchen Display System (KDS) API routes for kitchen chefs and floor staff."""

from functools import partial
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.core.deps import StoreContext, require_roles
from app.engine.outbox import dispatch_store_outbox
from app.modules.table_kot import list_kots, update_kot_status
from app.schemas.restaurant import KotOut, UpdateKotStatusRequest

router = APIRouter(prefix="/kds", tags=["kds"])


@router.get("/kots", response_model=list[KotOut])
async def get_kds_kots(
    ctx: Annotated[
        StoreContext,
        Depends(require_roles("owner", "manager", "cashier", "captain", "kitchen_chef")),
    ],
    station: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    active_only: bool = Query(default=True),
    limit: int = Query(default=100, ge=1, le=200),
) -> list[KotOut]:
    return await list_kots(
        ctx.session,
        station=station,
        status_filter=status_filter,
        active_only=active_only,
        limit=limit,
    )


@router.patch("/kots/{kot_id}/status", response_model=KotOut)
async def patch_kds_kot_status(
    kot_id: UUID,
    req: UpdateKotStatusRequest,
    ctx: Annotated[
        StoreContext,
        Depends(require_roles("owner", "manager", "captain", "kitchen_chef")),
    ],
) -> KotOut:
    updated = await update_kot_status(
        ctx.session,
        store_id=ctx.store_id,
        kot_id=kot_id,
        target_status=req.status,
        user_id=ctx.user_id,
    )
    ctx.on_commit(partial(dispatch_store_outbox, ctx.store_id, ctx.user_id))
    return updated
