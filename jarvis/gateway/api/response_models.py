from typing import Any, Literal

from pydantic import BaseModel, ConfigDict


class APIResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class StatusResponse(APIResponse):
    status: Literal["ok"]


class ToolsResponse(APIResponse):
    tools: list[str]


class ToolRunResponse(APIResponse):
    tool: str
    success: bool
    output: Any
    error: str | None


class CommandResponse(APIResponse):
    success: bool
    response: str
    error: str | None
    recognized: bool
    exit_requested: bool


class PendingApproval(APIResponse):
    request_id: str
    reason: str
    step_id: str


class ApprovalsResponse(APIResponse):
    pending: list[PendingApproval]


class ApprovalDecisionResponse(APIResponse):
    status: Literal["pending", "granted", "rejected"]
    request_id: str


class TaskItem(APIResponse):
    task_id: str
    agent: str
    description: str
    success: bool
    error: str | None
    created_at: str


class TasksResponse(APIResponse):
    tasks: list[TaskItem]


class TokenTotals(APIResponse):
    tokens_in: int
    tokens_out: int


class AgentUsage(APIResponse):
    agent: str
    calls: int
    tin: int
    tout: int
    cost: float


class UsageStatsResponse(APIResponse):
    days: int
    total_cost_usd: float
    total_tokens: TokenTotals
    by_agent: list[AgentUsage]


class SystemStatsResponse(APIResponse):
    os: str
    os_version: str
    machine: str
    processor: str
    username: str
    cpu_usage_percent: float
    ram_total_gb: float
    ram_available_gb: float
    ram_usage_percent: float
    disk_usage_percent: float | None
    disk_info: str


class AgentStatus(APIResponse):
    name: str
    description: str
    state: str
    label: str


class AgentsResponse(APIResponse):
    agents: list[AgentStatus]


class LogsResponse(APIResponse):
    logs: list[str]
    count: int
    path: str | None = None
    error: str | None = None


class SettingsResponse(APIResponse):
    app_name: str
    version: str
    environment: str
    auth_enabled: bool
    telegram_configured: bool
    deepseek_configured: bool
    github_configured: bool
    daily_budget_usd: str
    tools_count: int


class WorkflowStepResponse(APIResponse):
    agent: str
    success: bool
    output: Any
    error: str | None


class WorkflowResponse(APIResponse):
    workflow_id: str
    success: bool
    started_at: str
    completed_at: str
    error: str | None
    results: dict[str, WorkflowStepResponse]


class WorkflowStartedResponse(APIResponse):
    status: Literal["started"]
    message: str


class ErrorResponse(APIResponse):
    detail: str


class ValidationIssue(APIResponse):
    loc: list[str]
    msg: str
    type: str


class ValidationErrorResponse(APIResponse):
    detail: list[ValidationIssue]


def api_error_responses(*extra_codes: int) -> dict[int, dict[str, Any]]:
    descriptions = {
        400: "Bad request",
        401: "Authentication required",
        403: "Permission denied",
        408: "Request timeout",
        404: "Resource not found",
        413: "Request body too large",
        422: "Request validation failed",
        429: "Too many requests",
        500: "Internal server error",
        504: "Operation timed out",
    }

    responses = {}

    for code in sorted({400, 401, 408, 413, 500, *extra_codes}):
        responses[code] = {
            "model": (
                ValidationErrorResponse
                if code == 422
                else ErrorResponse
            ),
            "description": descriptions[code],
        }

        if code == 429:
            responses[code]["headers"] = {
                "Retry-After": {
                    "description": "Seconds until the next attempt",
                    "schema": {"type": "integer", "minimum": 1},
                },
            }

    return responses


class LivenessResponse(APIResponse):
    status: Literal["alive"]


class ReadinessResponse(APIResponse):
    status: Literal["ready", "not_ready"]
