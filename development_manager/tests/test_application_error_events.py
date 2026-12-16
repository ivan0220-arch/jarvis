import pytest

from development_manager.core.application import Application
from development_manager.core.event_types import EventType


class FailingRegistry:
    async def initialize_all(self):
        pass

    async def start_all(self):
        raise RuntimeError("simulated startup failure")

    async def stop_all(self):
        pass

    async def health_check_all(self):
        return {}


async def test_application_error_event_on_startup_failure():
    app = Application(registry=FailingRegistry())

    with pytest.raises(Exception):
        await app.start()

    errors = [
        event
        for event in app.event_history.get_all()
        if event.name == EventType.APPLICATION_ERROR.value
    ]

    assert len(errors) == 1
    assert errors[0].payload["operation"] == "start"
    assert "simulated" in errors[0].payload["error"]