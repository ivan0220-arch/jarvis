from enum import StrEnum


class EventType(StrEnum):
    APPLICATION_STARTED = "application.started"
    APPLICATION_STOPPED = "application.stopped"
    APPLICATION_ERROR = "application.error"

    COMPONENT_INITIALIZED = "component.initialized"
    COMPONENT_STARTED = "component.started"
    COMPONENT_STOPPED = "component.stopped"
    COMPONENT_ERROR = "component.error"

    TASK_CREATED = "task.created"
    TASK_UPDATED = "task.updated"
    TASK_STARTED = "task.started"
    TASK_COMPLETED = "task.completed"
    TASK_FAILED = "task.failed"
    TASK_CANCELLED = "task.cancelled"

    AGENT_REGISTERED = "agent.registered"
    AGENT_STARTED = "agent.started"
    AGENT_COMPLETED = "agent.completed"
    AGENT_FAILED = "agent.failed"

    WORKFLOW_STARTED = "workflow.started"
    WORKFLOW_COMPLETED = "workflow.completed"
    WORKFLOW_FAILED = "workflow.failed"
    WORKFLOW_CANCELLED = "workflow.cancelled"

    RESOURCE_WARNING = "resource.warning"
    RESOURCE_LIMIT_REACHED = "resource.limit_reached"

    APPROVAL_REQUESTED = "approval.requested"
    APPROVAL_GRANTED = "approval.granted"
    APPROVAL_REJECTED = "approval.rejected"

    SECURITY_WARNING = "security.warning"
    SECURITY_VIOLATION = "security.violation"
