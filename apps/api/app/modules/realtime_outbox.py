"""Post-commit bridge forwarding committed OutboxEvents into the store-scoped WebSocket hub."""

from app.engine.outbox import outbox_dispatcher
from app.models.inventory_orders import OutboxEvent
from app.realtime.ws_hub import ws_hub

REALTIME_EVENT_TYPES = frozenset(
    {
        "kot.created",
        "kot.status",
        "table.status",
        "order.ready",
        "order.billed",
        "invoice.paid",
        "payment.recorded",
        "invoice.voided",
        "NEGATIVE_STOCK",
        "TAX_DRIFT",
        "udhaar.collected",
        "purchase.recorded",
    }
)


async def _publish_outbox_event_to_ws(ev: OutboxEvent) -> None:
    if ev.event_type not in REALTIME_EVENT_TYPES:
        return
    await ws_hub.publish(
        store_id=ev.store_id,
        event_type=ev.event_type,
        event_id=ev.id,
        payload=ev.payload or {},
        created_at=ev.created_at,
    )


def ensure_realtime_outbox_bridge() -> None:
    """Register persistent bridge forwarding committed outbox events to WebSockets."""
    outbox_dispatcher.subscribe_system(_publish_outbox_event_to_ws)
