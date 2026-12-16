class DevelopmentManagerError(Exception):
    """Base exception for Development Manager."""


class ConfigurationError(DevelopmentManagerError):
    """Invalid application configuration."""


class ComponentError(DevelopmentManagerError):
    """Component initialization or execution failure."""


class AgentError(DevelopmentManagerError):
    """Agent execution or communication failure."""


class TaskError(DevelopmentManagerError):
    """Task creation, validation or execution failure."""


class WorkflowError(DevelopmentManagerError):
    """Workflow execution failure."""


class ResourceLimitError(DevelopmentManagerError):
    """Resource limit exceeded."""


class SecurityError(DevelopmentManagerError):
    """Security policy violation."""


class ApprovalRequiredError(DevelopmentManagerError):
    """Operation requires user approval."""
