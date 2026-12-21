"""Deterministic priority-ordered hook bus for order lifecycle transitions."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

HookEventName = str
HookFn = Callable[["HookContext"], Awaitable[None]]


@dataclass
class HookContext:
    session: AsyncSession
    store_id: UUID
    user_id: UUID | None
    order: Any | None = None
    data: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class _RegisteredHook:
    event_name: HookEventName
    priority: int
    seq: int
    name: str
    fn: HookFn


class HookBus:
    """Runs module hook subscribers deterministically inside a single DB transaction."""

    def __init__(self) -> None:
        self._hooks: dict[HookEventName, list[_RegisteredHook]] = {}
        self._seq = 0

    def register(
        self,
        event_name: HookEventName,
        *,
        priority: int,
        name: str,
        fn: HookFn,
    ) -> None:
        self._seq += 1
        entries = self._hooks.setdefault(event_name, [])
        entries.append(
            _RegisteredHook(
                event_name=event_name,
                priority=priority,
                seq=self._seq,
                name=name,
                fn=fn,
            )
        )
        entries.sort(key=lambda item: (item.priority, item.seq))

    def list_hooks(self, event_name: HookEventName) -> list[str]:
        return [h.name for h in self._hooks.get(event_name, [])]

    async def emit(self, event_name: HookEventName, ctx: HookContext) -> None:
        for hook in self._hooks.get(event_name, []):
            await hook.fn(ctx)
