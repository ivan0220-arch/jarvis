from development_manager.core.application import Application
from development_manager.core.event_types import EventType


async def test_lifecycle_events_recorded():
    app = Application()

    await app.start()
    await app.stop()

    events = [event.name for event in app.event_history.get_all()]

    assert EventType.APPLICATION_STARTED.value in events
    assert EventType.APPLICATION_STOPPED.value in events