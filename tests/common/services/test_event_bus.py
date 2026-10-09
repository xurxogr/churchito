"""Tests for the event bus."""

import asyncio
from typing import Any
from unittest.mock import MagicMock

import pytest

from discord_bot.common.services.event_bus import EventBus, get_event_bus


def test_get_event_bus_singleton() -> None:
    """Test that get_event_bus returns the same instance."""
    bus1 = get_event_bus()
    bus2 = get_event_bus()

    assert bus1 is bus2


def test_emit_no_subscribers() -> None:
    """Test that emit works with no subscribers."""
    event_bus = EventBus()
    # Should not raise
    event_bus.emit("test.event", {"foo": "bar"})


def test_subscribe_sync_handler_receives_data() -> None:
    """A synchronous handler is called with the event payload."""
    event_bus = EventBus()
    handler = MagicMock()
    event_bus.subscribe(event_type="test.event", handler=handler)

    event_bus.emit("test.event", {"foo": "bar"})

    handler.assert_called_once_with({"foo": "bar"})


def test_emit_only_reaches_matching_event_type() -> None:
    """Handlers subscribed to a different event are not called."""
    event_bus = EventBus()
    handler = MagicMock()
    event_bus.subscribe(event_type="other.event", handler=handler)

    event_bus.emit("test.event", {})

    handler.assert_not_called()


def test_subscribe_same_handler_twice_registers_once() -> None:
    """Subscribing the same handler twice does not duplicate deliveries."""
    event_bus = EventBus()
    handler = MagicMock()
    event_bus.subscribe(event_type="test.event", handler=handler)
    event_bus.subscribe(event_type="test.event", handler=handler)

    event_bus.emit("test.event", {})

    handler.assert_called_once()


def test_unsubscribe_stops_deliveries() -> None:
    """An unsubscribed handler no longer receives events."""
    event_bus = EventBus()
    handler = MagicMock()
    event_bus.subscribe(event_type="test.event", handler=handler)

    event_bus.unsubscribe(event_type="test.event", handler=handler)
    event_bus.emit("test.event", {})

    handler.assert_not_called()


def test_unsubscribe_unknown_handler_is_noop() -> None:
    """Unsubscribing a handler that was never registered does not raise."""
    event_bus = EventBus()

    event_bus.unsubscribe(event_type="test.event", handler=MagicMock())


def test_sync_handler_failure_does_not_stop_others() -> None:
    """A failing handler is logged and the remaining handlers still run."""
    event_bus = EventBus()
    failing = MagicMock(side_effect=RuntimeError("boom"))
    failing.__name__ = "failing"
    second = MagicMock()
    event_bus.subscribe(event_type="test.event", handler=failing)
    event_bus.subscribe(event_type="test.event", handler=second)

    event_bus.emit("test.event", {})

    second.assert_called_once()


async def test_async_handler_runs_in_background() -> None:
    """A coroutine handler is scheduled and completes after emit returns."""
    event_bus = EventBus()
    received: list[dict[str, Any]] = []

    async def handler(data: dict[str, Any]) -> None:
        await asyncio.sleep(0)
        received.append(data)

    event_bus.subscribe(event_type="test.event", handler=handler)

    event_bus.emit("test.event", {"foo": "bar"})
    assert received == []

    await event_bus.drain()
    assert received == [{"foo": "bar"}]


async def test_async_handler_failure_is_logged_not_raised() -> None:
    """A coroutine handler that raises is reported and does not break draining."""
    event_bus = EventBus()
    calls: list[str] = []

    async def failing(_data: dict[str, Any]) -> None:
        raise RuntimeError("boom")

    async def second(_data: dict[str, Any]) -> None:
        calls.append("second")

    event_bus.subscribe(event_type="test.event", handler=failing)
    event_bus.subscribe(event_type="test.event", handler=second)

    event_bus.emit("test.event", {})
    await event_bus.drain()

    assert calls == ["second"]


def test_async_handler_without_running_loop_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    """Emitting to a coroutine handler outside an event loop logs an error."""
    event_bus = EventBus()

    async def handler(_data: dict[str, Any]) -> None:  # pragma: no cover - never awaited
        pass

    event_bus.subscribe(event_type="test.event", handler=handler)

    with caplog.at_level("ERROR"):
        event_bus.emit("test.event", {})

    assert "no running event loop" in caplog.text


async def test_drain_without_tasks_returns_immediately() -> None:
    """Draining an idle bus completes without waiting."""
    event_bus = EventBus()

    await event_bus.drain()
