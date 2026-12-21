"""Authenticated tenant-isolated WebSocket endpoint scoped by JWT store_id."""

import jwt
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy import select

from app.core.db import get_session_factory, set_tenant_context
from app.core.security import decode_access_token
from app.models.foundation import StoreMembership, User
from app.realtime.ws_hub import ws_hub

router = APIRouter(tags=["realtime"])


def _extract_ws_token(websocket: WebSocket) -> str | None:
    q_token = websocket.query_params.get("token")
    if q_token and q_token.strip():
        return q_token.strip()
    auth = websocket.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return None


@router.websocket("/ws")
async def store_events_websocket(websocket: WebSocket) -> None:
    token = _extract_ws_token(websocket)
    if not token:
        await websocket.close(code=4401, reason="Authentication token required.")
        return

    try:
        claims = decode_access_token(token)
    except jwt.PyJWTError:
        await websocket.close(code=4401, reason="Invalid or expired access token.")
        return

    if claims.store_id is None:
        await websocket.close(code=4403, reason="Store context required in token.")
        return

    factory = get_session_factory()
    if factory is None:
        await websocket.close(code=1013, reason="Database unavailable.")
        return

    role: str | None = None
    async with factory() as session:
        async with session.begin():
            await set_tenant_context(
                session, store_id=claims.store_id, user_id=claims.user_id
            )
            row = (
                await session.execute(
                    select(StoreMembership, User.is_active)
                    .join(User, User.id == StoreMembership.user_id)
                    .where(
                        StoreMembership.store_id == claims.store_id,
                        StoreMembership.user_id == claims.user_id,
                        StoreMembership.is_active.is_(True),
                    )
                )
            ).first()
            if row is not None and row[1]:
                role = row[0].role

    if role is None:
        await websocket.close(code=4403, reason="Active store membership required.")
        return

    station = websocket.query_params.get("station")
    await ws_hub.connect(
        websocket,
        store_id=claims.store_id,
        user_id=claims.user_id,
        role=role,
        station=station,
    )
    try:
        while True:
            msg = await websocket.receive_text()
            if msg.strip().lower() == "ping":
                await websocket.send_json({"event_type": "pong", "store_id": str(claims.store_id)})
    except WebSocketDisconnect:
        pass
    finally:
        await ws_hub.disconnect(websocket, store_id=claims.store_id)
