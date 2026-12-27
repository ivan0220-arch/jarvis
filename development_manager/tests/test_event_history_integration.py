import pytest

from development_manager.agents.base_agent import AgentTask
from development_manager.core.application import Application
from development_manager.core.event_bus import EventBus
from development_manager.core.event_history import EventHistory
from development_manager.core.events import Event
from development_manager.core.event_types import EventType
from development_manager.execution.workflow_engine import (
    Workflow,
    WorkflowEngine,
    WorkflowStep,
)


async def test_application_records_all_publications():
    bus = EventBus()
    history = EventHistory()

    app = Application(
        event_bus=bus,
        event_history=history,
    )

    received = []

    async def healthy_handler(event):
        received.append(event.event_id)

    async def broken_handler(event):
        raise RuntimeError("Simulated subscriber failure")

    await bus.subscribe("integration.event", healthy_handler)
    await bus.subscribe("integration.event", broken_handler)

    direct = Event(name="integration.event")
    through_app = Event(name="integration.event")
    no_subscribers = Event(name="integration.no_subscribers")

    await bus.publish(direct)
    await app.publish_event(through_app)
    await bus.publish(no_subscribers)

    assert received == [
        direct.event_id,
        through_app.event_id,
    ]

    assert history.get_all() == (
        direct,
        through_app,
        no_subscribers,
    )

    assert history.size == 3
    assert bus.stats["failed_calls"] == 2
    assert bus.stats["successful_calls"] == 2
    assert bus.stats["active_handlers"] == 0

    # Duplicate publication must not duplicate history
    with pytest.raises(ValueError, match="Duplicate event ID"):
        await app.publish_event(through_app)

    assert history.size == 3


async def test_workflow_events_are_recorded_in_history(
    orchestrator_component,
):
    app = Application()
    app.registry.register(orchestrator_component)

    received = []

    async def collect_event(event):
        received.append(event)

    types = (
        EventType.WORKFLOW_STARTED,
        EventType.WORKFLOW_COMPLETED,
        EventType.WORKFLOW_FAILED,
        EventType.TASK_STARTED,
        EventType.TASK_COMPLETED,
        EventType.TASK_FAILED,
    )

    for event_type in types:
        await app.event_bus.subscribe(
            event_type.value,
            collect_event,
        )

    await app.start()

    try:
        engine = WorkflowEngine(
            orchestrator_component.orchestrator,
            event_bus=app.event_bus,
        )

        for workflow_id, tool in (
            ("HISTORY-OK", "echo"),
            ("HISTORY-FAIL", "unknown_history_tool"),
            ("HISTORY-RECOVERED", "echo"),
        ):
            workflow = Workflow(
                workflow_id=workflow_id,
                steps=[
                    WorkflowStep(
                        agent_name="Architect Agent",
                        task=AgentTask(
                            task_id=f"{workflow_id}-TASK",
                            description="Event history integration",
                            context={
                                "tool": tool,
                                "arguments": {"value": 42},
                            },
                        ),
                    ),
                ],
            )

            result = await engine.run(workflow)

            assert result.success is (
                workflow_id != "HISTORY-FAIL"
            )

    finally:
        await app.stop()

    history = app.event_history.get_all()

    workflow_events = [
        event
        for event in history
        if event.payload.get("workflow_id")
    ]

    assert len(received) == 12
    assert workflow_events == received

    ids = [event.event_id for event in history]

    assert len(ids) == len(set(ids))

    assert history[0].name == EventType.APPLICATION_STARTED.value
    assert history[-1].name == EventType.APPLICATION_STOPPED.value

    assert len(
        app.event_history.get_by_type(
            EventType.WORKFLOW_FAILED.value
        )
    ) == 1

    assert len(
        app.event_history.get_by_type(
            EventType.WORKFLOW_COMPLETED.value
        )
    ) == 2
