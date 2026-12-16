from development_manager.core.application import Application
from development_manager.core.events import Event


async def test_publish_event_records_history():
    app = Application()

    received = []

    async def handler(event):
        received.append(event.event_id)

    await app.event_bus.subscribe("TEST_EVENT", handler)

    event = Event(
        name="TEST_EVENT",
        payload={"message": "test"},
        source="test",
    )

    handlers_count = await app.publish_event(event)

    assert handlers_count == 1
    assert app.event_history.size == 1
    assert app.event_history.get(event.event_id) is not None
    assert received == [event.event_id]