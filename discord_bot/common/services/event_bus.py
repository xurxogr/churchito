"""Event bus implementation for pub/sub pattern.

Cogs talk to each other through this bus instead of importing one another.
Handlers may be plain functions or coroutine functions: a coroutine handler
is scheduled as a tracked background task, so ``emit`` never blocks the
caller and a failing handler never interrupts delivery to the others.
"""

import asyncio
import inspect
import logging
from collections import defaultdict
from collections.abc import Awaitable, Callable
from functools import lru_cache
from typing import Any

from discord_bot.common.utils.background_tasks import BackgroundTasks

logger = logging.getLogger(__name__)


EventHandler = Callable[[dict[str, Any]], None | Awaitable[None]]


class EventBus:
    """Simple event bus for publishing and subscribing to events."""

    def __init__(self) -> None:
        """Initialize the event bus."""
        self._subscribers: dict[str, list[EventHandler]] = defaultdict(list)
        self._tasks = BackgroundTasks(logger=logger)

    def subscribe(self, *, event_type: str, handler: EventHandler) -> None:
        """Register a handler for an event type.

        Registering the same handler twice for the same event is a no-op.

        Args:
            event_type (str): The event type to listen for
            handler (EventHandler): Sync or async callable receiving the event data
        """
        handlers = self._subscribers[event_type]
        if handler not in handlers:
            handlers.append(handler)

    def unsubscribe(self, *, event_type: str, handler: EventHandler) -> None:
        """Remove a previously registered handler.

        Args:
            event_type (str): The event type the handler was registered for
            handler (EventHandler): The handler to remove; unknown handlers are ignored
        """
        handlers = self._subscribers.get(event_type)
        if handlers and handler in handlers:
            handlers.remove(handler)

    def emit(self, event_type: str, data: dict[str, Any]) -> None:
        """Emit an event to all subscribed handlers.

        Sync handlers run inline. Async handlers are scheduled on the running
        event loop and awaited through :meth:`drain`.

        Args:
            event_type (str): The event type being emitted
            data (dict[str, Any]): Event data to pass to handlers
        """
        handlers = list(self._subscribers.get(event_type, []))
        logger.debug(f"Emitting event '{event_type}' to {len(handlers)} handler(s)")

        for handler in handlers:
            self._dispatch(event_type=event_type, handler=handler, data=data)

    def _dispatch(self, *, event_type: str, handler: EventHandler, data: dict[str, Any]) -> None:
        """Run one handler, isolating its failure from the rest of the emission.

        Args:
            event_type (str): The event type being emitted
            handler (EventHandler): The handler to run
            data (dict[str, Any]): Event data to pass to the handler
        """
        name = getattr(handler, "__qualname__", repr(handler))
        try:
            result = handler(data)
        except Exception as e:
            logger.error(
                f"Error in event handler {name} for event '{event_type}': {e}",
                exc_info=True,
            )
            return

        if not inspect.isawaitable(result):
            return

        try:
            asyncio.get_running_loop()
        except RuntimeError:
            logger.error(
                f"Cannot run async event handler {name} for event '{event_type}': "
                "no running event loop"
            )
            if inspect.iscoroutine(result):
                result.close()
            return

        self._tasks.spawn(_await(result), name=f"{event_type}:{name}")

    async def drain(self) -> None:
        """Wait until every scheduled async handler has finished."""
        await self._tasks.drain()


async def _await(result: Awaitable[None]) -> None:
    """Wrap an awaitable in a coroutine so it can be scheduled as a task.

    Args:
        result (Awaitable[None]): The awaitable returned by an async handler
    """
    await result


@lru_cache
def get_event_bus() -> EventBus:
    """Get the global event bus instance.

    Returns:
        EventBus: The global event bus singleton
    """
    return EventBus()
