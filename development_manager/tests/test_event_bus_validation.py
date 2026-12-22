import pytest

from development_manager.core.event_bus import EventBus
from development_manager.core.events import Event
from development_manager.core.exceptions import ComponentError


@pytest.mark.parametrize(
    "timeout",
    [0, -1, True, None, "1", float("nan"), float("inf")],
)
def test_invalid_handler_timeout(timeout):
    with pytest.raises(ComponentError):
        EventBus(handler_timeout_seconds=timeout)


@pytest.mark.parametrize(
    "limit",
    [0, -1, True, None, "2", 1.5, float("inf")],
)
def test_invalid_concurrency_limit(limit):
    with pytest.raises(ComponentError):
        EventBus(max_concurrent_handlers=limit)


@pytest.mark.parametrize("event", [None, {}, "test.event"])
async def test_publish_invalid_event(event):
    bus = EventBus()

    with pytest.raises(ComponentError):
        await bus.publish(event)


@pytest.mark.parametrize("name", ["", "   ", None])
async def test_publish_invalid_event_name(name):
    bus = EventBus()

    with pytest.raises(ComponentError):
        await bus.publish(Event(name=name))


@pytest.mark.parametrize("name", [None, "", []])
async def test_handler_count_invalid_name(name):
    bus = EventBus()

    with pytest.raises(ComponentError):
        await bus.handler_count(name)


@pytest.mark.parametrize("subscription", [None, {}, "invalid"])
async def test_unsubscribe_invalid_subscription(subscription):
    bus = EventBus()

    with pytest.raises(ComponentError):
        await bus.unsubscribe(subscription)
