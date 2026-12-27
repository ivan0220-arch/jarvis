import pytest

from jarvis.gateway.api.server import app


@pytest.mark.parametrize(
    "path,method,fields",
    [
        ("/api/tools", "get", {"tools"}),
        (
            "/api/tools/{tool_name}",
            "post",
            {"tool", "success", "output", "error"},
        ),
        (
            "/api/command",
            "post",
            {
                "success", "response", "error",
                "recognized", "exit_requested",
            },
        ),
        ("/api/auth/login", "post", {"status"}),
        ("/api/auth/logout", "post", {"status"}),
        ("/api/approvals", "get", {"pending"}),
        (
            "/api/approvals/{request_id}/grant",
            "post",
            {"status", "request_id"},
        ),
        (
            "/api/approvals/{request_id}/reject",
            "post",
            {"status", "request_id"},
        ),
    ],
)
def test_api_response_contract(path, method, fields):
    schema = app.openapi()

    response_schema = (
        schema["paths"][path][method]["responses"]["200"]
        ["content"]["application/json"]["schema"]
    )

    assert "$ref" in response_schema

    model_name = response_schema["$ref"].split("/")[-1]
    model = schema["components"]["schemas"][model_name]

    assert set(model["properties"]) == fields
    assert set(model["required"]) == fields


@pytest.mark.parametrize(
    "path,method,required,optional",
    [
        ("/api/tasks", "get", {"tasks"}, set()),
        (
            "/api/usage/stats",
            "get",
            {"days", "total_cost_usd", "total_tokens", "by_agent"},
            set(),
        ),
        (
            "/api/system/stats",
            "get",
            {
                "os", "os_version", "machine", "processor", "username",
                "cpu_usage_percent", "ram_total_gb", "ram_available_gb",
                "ram_usage_percent", "disk_usage_percent", "disk_info",
            },
            set(),
        ),
        ("/api/agents/status", "get", {"agents"}, set()),
        ("/api/logs", "get", {"logs", "count"}, {"path", "error"}),
        (
            "/api/settings/summary",
            "get",
            {
                "app_name", "version", "environment", "auth_enabled",
                "telegram_configured", "deepseek_configured",
                "github_configured", "daily_budget_usd", "tools_count",
            },
            set(),
        ),
        (
            "/api/workflows/demo",
            "post",
            {
                "workflow_id", "success", "started_at",
                "completed_at", "error", "results",
            },
            set(),
        ),
        (
            "/api/workflows/approval-demo",
            "post",
            {"status", "message"},
            set(),
        ),
    ],
)
def test_dashboard_response_contract(path, method, required, optional):
    schema = app.openapi()

    response_schema = (
        schema["paths"][path][method]["responses"]["200"]
        ["content"]["application/json"]["schema"]
    )

    assert "$ref" in response_schema

    model_name = response_schema["$ref"].split("/")[-1]
    model = schema["components"]["schemas"][model_name]

    assert set(model["properties"]) == required | optional
    assert set(model["required"]) == required


@pytest.mark.parametrize(
    "path,method,extra_codes",
    [
        ("/api/tasks", "get", []),
        ("/api/tools", "get", []),
        ("/api/tools/{tool_name}", "post", [404, 422]),
        ("/api/usage/stats", "get", [422]),
        ("/api/system/stats", "get", []),
        ("/api/approvals", "get", []),
        (
            "/api/approvals/{request_id}/grant",
            "post",
            [403, 404, 422],
        ),
        (
            "/api/approvals/{request_id}/reject",
            "post",
            [403, 404, 422],
        ),
        ("/api/workflows/demo", "post", []),
        ("/api/workflows/approval-demo", "post", []),
        ("/api/agents/status", "get", []),
        ("/api/command", "post", [422]),
        ("/api/auth/login", "post", [422, 429]),
        ("/api/auth/logout", "post", []),
        ("/api/logs", "get", [422]),
        ("/api/settings/summary", "get", []),
    ],
)
def test_documented_http_errors(path, method, extra_codes):
    schema = app.openapi()
    responses = schema["paths"][path][method]["responses"]

    for code in [400, 401, 408, 413, 500] + extra_codes:
        assert str(code) in responses

        response_schema = (
            responses[str(code)]["content"]
            ["application/json"]["schema"]
        )

        expected_model = (
            "ValidationErrorResponse" if code == 422
            else "ErrorResponse"
        )

        assert response_schema["$ref"].endswith(
            "/" + expected_model
        )

    if 429 in extra_codes:
        assert "Retry-After" in responses["429"]["headers"]
