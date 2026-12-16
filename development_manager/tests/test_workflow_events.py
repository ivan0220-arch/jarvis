
from development_manager.agents.base_agent import AgentResult, AgentTask
from development_manager.core.application import Application
from development_manager.core.event_types import EventType
from development_manager.execution.workflow_engine import (
    Workflow,
    WorkflowEngine,
    WorkflowStep,
)


async def test_workflow_publishes_success_events(orchestrator_component):
    app = Application()
    app.registry.register(orchestrator_component)

    received_events = []

    async def collect_event(event):
        received_events.append(event)

    await app.event_bus.subscribe(
        EventType.WORKFLOW_STARTED.value,
        collect_event,
    )
    await app.event_bus.subscribe(
        EventType.TASK_STARTED.value,
        collect_event,
    )
    await app.event_bus.subscribe(
        EventType.TASK_COMPLETED.value,
        collect_event,
    )
    await app.event_bus.subscribe(
        EventType.WORKFLOW_COMPLETED.value,
        collect_event,
    )

    await app.start()

    try:
        engine = WorkflowEngine(
            orchestrator_component.orchestrator,
            event_bus=app.event_bus,
        )

        workflow = Workflow(
            workflow_id="WF-EVENT-001",
            steps=[
                WorkflowStep(
                    agent_name="Architect Agent",
                    task=AgentTask(
                        task_id="ARCH-EVENT-001",
                        description="Scan project",
                        context={"arguments": {"root": "."}},
                    ),
                ),
            ],
        )

        result = await engine.run(workflow)

        assert result.success is True

        event_names = [event.name for event in received_events]

        assert event_names == [
            EventType.WORKFLOW_STARTED.value,
            EventType.TASK_STARTED.value,
            EventType.TASK_COMPLETED.value,
            EventType.WORKFLOW_COMPLETED.value,
        ]

        task_started = received_events[1]
        assert task_started.payload["workflow_id"] == "WF-EVENT-001"
        assert task_started.payload["task_id"] == "ARCH-EVENT-001"

    finally:
        await app.stop()


async def test_workflow_publishes_failure_events(orchestrator_component):
    app = Application()
    app.registry.register(orchestrator_component)

    received_events = []

    async def collect_event(event):
        received_events.append(event)

    await app.event_bus.subscribe(
        EventType.WORKFLOW_STARTED.value,
        collect_event,
    )
    await app.event_bus.subscribe(
        EventType.TASK_STARTED.value,
        collect_event,
    )
    await app.event_bus.subscribe(
        EventType.TASK_FAILED.value,
        collect_event,
    )
    await app.event_bus.subscribe(
        EventType.WORKFLOW_FAILED.value,
        collect_event,
    )

    await app.start()

    try:
        engine = WorkflowEngine(
            orchestrator_component.orchestrator,
            event_bus=app.event_bus,
        )

        workflow = Workflow(
            workflow_id="WF-EVENT-FAIL",
            steps=[
                WorkflowStep(
                    agent_name="Architect Agent",
                    task=AgentTask(
                        task_id="ARCH-EVENT-FAIL",
                        description="Invalid dependency",
                    ),
                    depends_on=("UNKNOWN-TASK",),
                ),
            ],
        )

        result = await engine.run(workflow)

        assert result.success is False

        event_names = [event.name for event in received_events]

        assert event_names == [
            EventType.WORKFLOW_STARTED.value,
            EventType.TASK_STARTED.value,
            EventType.TASK_FAILED.value,
            EventType.WORKFLOW_FAILED.value,
        ]

        task_failed = received_events[2]
        assert task_failed.payload["task_id"] == "ARCH-EVENT-FAIL"
        assert "depends on unfinished" in task_failed.payload["error"]

    finally:
        await app.stop()


async def test_workflow_without_event_bus_still_works(orchestrator_component):
    app = Application()
    app.registry.register(orchestrator_component)
    await app.start()

    try:
        engine = WorkflowEngine(
            orchestrator_component.orchestrator,
        )

        workflow = Workflow(
            workflow_id="WF-NO-EVENT-BUS",
            steps=[
                WorkflowStep(
                    agent_name="Architect Agent",
                    task=AgentTask(
                        task_id="ARCH-NO-EVENT-BUS",
                        description="Scan project",
                        context={"arguments": {"root": "."}},
                    ),
                ),
            ],
        )

        result = await engine.run(workflow)

        assert result.success is True
        assert "ARCH-NO-EVENT-BUS" in result.results

    finally:
        await app.stop()
