"""Authenticated multi-tenant WebSocket hub scoped strictly by store_id."""

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import WebSocket


@dataclass(frozen=True)
class _WsSubscriber:
    websocket: WebSocket
    store_id: UUID
    user_id: UUID
    role: str
    station: str | None = None


class StoreWebSocketHub:
    """In-memory async connection hub enforcing strict per-store_id isolation."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._by_store: dict[UUID, dict[WebSocket, _WsSubscriber]] = {}

    async def connect(
        self,
        websocket: WebSocket,
        *,
        store_id: UUID,
        user_id: UUID,
        role: str,
        station: str | None = None,
    ) -> None:
        await websocket.accept()
        sub = _WsSubscriber(
            websocket=websocket,
            store_id=store_id,
            user_id=user_id,
            role=role,
            station=station.strip().lower() if station and station.strip() else None,
        )
        async with self._lock:
            self._by_store.setdefault(store_id, {})[websocket] = sub
        await websocket.send_json(
            {
                "event_type": "ws.connected",
                "store_id": str(store_id),
                "role": role,
                "station": sub.station,
                "timestamp": datetime.now(UTC).isoformat(),
            }
        )

    async def disconnect(self, websocket: WebSocket, *, store_id: UUID) -> None:
        async with self._lock:
            subs = self._by_store.get(store_id)
            if subs is not None:
                subs.pop(websocket, None)
                if not subs:
                    self._by_store.pop(store_id, None)

    async def connection_count(self, store_id: UUID | None = None) -> int:
        async with self._lock:
            if store_id is None:
                return sum(len(v) for v in self._by_store.values())
            return len(self._by_store.get(store_id, {}))

    async def publish(
        self,
        *,
        store_id: UUID,
        event_type: str,
        event_id: UUID | str,
        payload: dict[str, Any],
        created_at: datetime | None = None,
    ) -> int:
        """Broadcast an outbox event strictly to authenticated sockets of store_id."""
        async with self._lock:
            subscribers = list(self._by_store.get(store_id, {}).values())

        if not subscribers:
            return 0

        message = {
            "event_id": str(event_id),
            "event_type": event_type,
            "store_id": str(store_id),
            "payload": payload,
            "created_at": (created_at or datetime.now(UTC)).isoformat(),
        }
        payload_station = (
            str(payload.get("station")).strip().lower() if payload.get("station") else None
        )

        sent = 0
        dead: list[WebSocket] = []
        for sub in subscribers:
            if sub.station and payload_station and sub.station != payload_station:
                continue
            try:
                await sub.websocket.send_json(message)
                sent += 1
            except Exception:
                dead.append(sub.websocket)

        if dead:
            async with self._lock:
                subs = self._by_store.get(store_id)
                if subs is not None:
                    for ws in dead:
                        subs.pop(ws, None)
                    if not subs:
                        self._by_store.pop(store_id, None)
        return sent


ws_hub = StoreWebSocketHub()
