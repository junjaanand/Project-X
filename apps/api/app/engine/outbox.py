"""Transactional outbox writer and post-commit dispatcher."""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.db import get_session_factory, tenant_transaction
from app.models.inventory_orders import OutboxEvent

OutboxHandler = Callable[[OutboxEvent], Awaitable[None]]


async def enqueue_outbox_event(
    session: AsyncSession,
    *,
    store_id: UUID,
    event_type: str,
    payload: dict[str, Any],
) -> OutboxEvent:
    """Write an outbox row inside the active DB transaction (no side effects before commit)."""
    event = OutboxEvent(
        store_id=store_id,
        event_type=event_type,
        payload=payload,
    )
    session.add(event)
    await session.flush()
    return event


class OutboxDispatcher:
    """Post-commit event dispatcher draining committed outbox_events rows."""

    def __init__(self) -> None:
        self._subscribers: dict[str, list[OutboxHandler]] = {}
        self._system_subscribers: list[OutboxHandler] = []

    def subscribe(self, event_type: str, handler: OutboxHandler) -> None:
        self._subscribers.setdefault(event_type, []).append(handler)

    def subscribe_system(self, handler: OutboxHandler) -> None:
        """Register a built-in dispatcher bridge (preserved across test clear_subscribers)."""
        if handler not in self._system_subscribers:
            self._system_subscribers.append(handler)

    def clear_subscribers(self) -> None:
        self._subscribers.clear()

    async def dispatch_pending(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        store_id: UUID,
        user_id: UUID | None = None,
    ) -> list[OutboxEvent]:
        """Drain and deliver pending outbox events strictly after outer commit."""
        dispatched: list[OutboxEvent] = []
        async with tenant_transaction(
            session_factory, store_id=store_id, user_id=user_id
        ) as session:
            events = (
                (
                    await session.execute(
                        select(OutboxEvent)
                        .where(OutboxEvent.dispatched_at.is_(None))
                        .order_by(OutboxEvent.created_at.asc())
                        .with_for_update(skip_locked=True)
                    )
                )
                .scalars()
                .all()
            )
            now = datetime.now(UTC)
            for ev in events:
                for sys_handler in self._system_subscribers:
                    await sys_handler(ev)
                for handler in self._subscribers.get(ev.event_type, []):
                    await handler(ev)
                for wildcard in self._subscribers.get("*", []):
                    await wildcard(ev)
                ev.dispatched_at = now
                dispatched.append(ev)
        return dispatched


outbox_dispatcher = OutboxDispatcher()


async def dispatch_store_outbox(store_id: UUID, user_id: UUID) -> None:
    """Drain committed outbox events for a store using the active session factory."""
    factory = get_session_factory()
    if factory is not None:
        await outbox_dispatcher.dispatch_pending(factory, store_id=store_id, user_id=user_id)
