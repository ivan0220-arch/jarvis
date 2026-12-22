import os
import psutil
from pathlib import Path
from contextlib import asynccontextmanager

from fastapi import (
    FastAPI,
    HTTPException,
    BackgroundTasks,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.encoders import jsonable_encoder
from development_manager.core.secret_masker import (
    mask_secrets,
    mask_sensitive_data,
)
from pydantic import BaseModel
from starlette.middleware.sessions import SessionMiddleware

from development_manager.knowledge.knowledge_base import KnowledgeBase
from development_manager.knowledge.feedback_store import FeedbackStore
from development_manager.knowledge.token_usage import TokenUsageTracker
from development_manager.core.tool import ToolRegistry, ToolRequest
from development_manager.tools import register_all_tools
from development_manager.security.approval_system import ApprovalSystem

from development_manager.core.application import Application
from development_manager.core.events import Event
from development_manager.core.event_types import EventType
from development_manager.agents.agent_registry import AgentRegistry
from development_manager.agents.architect_agent import ArchitectAgent
from development_manager.agents.developer_agent import DeveloperAgent
from development_manager.agents.security_agent import SecurityAgent
from development_manager.agents.testing_agent import TestingAgent
from development_manager.core.orchestrator_component import OrchestratorComponent
from development_manager.execution.workflow_engine import (
    Workflow,
    WorkflowEngine,
    WorkflowStep,
)
from development_manager.agents.base_agent import AgentTask

from jarvis.core.system_info import SystemInfo
from jarvis.gateway.api.websocket import WebSocketManager
from jarvis.gateway.api.api_keys import get_api_key_store
from jarvis.gateway.api.rate_limit import RateLimiter
from jarvis.gateway.api.auth import (
    AuthMiddleware,
    SESSION_KEY,
    is_auth_disabled,
    check_password,
    get_password,
    get_session_secret_key,
    get_session_cookie_secure,
)


# --- Init: DB, tools, security, feedback, token tracking ---

KB_PATH = Path("development_manager/storage/data/test_kb.sqlite3")
if not KB_PATH.exists():
    KB_PATH.parent.mkdir(parents=True, exist_ok=True)

kb = KnowledgeBase(KB_PATH)
approval_system = ApprovalSystem(
    default_timeout=120.0,
    auto_approve=False,
)

tools = ToolRegistry()
register_all_tools(
    tools,
    approval_system=approval_system,
)

login_limiter = RateLimiter(
    max_attempts=5,
    window_seconds=60,
    block_seconds=300,
)
feedback_store = FeedbackStore(KB_PATH.parent / "feedback.sqlite3")
token_tracker = TokenUsageTracker()


# --- Init: agents, orchestrator, websocket manager ---

wf_app = Application()
websocket_manager = WebSocketManager(wf_app.event_bus)
system_info = SystemInfo()

wf_registry = AgentRegistry()
wf_registry.register(ArchitectAgent(tools=tools))
wf_registry.register(DeveloperAgent(tools=tools))
wf_registry.register(SecurityAgent(tools=tools))
wf_registry.register(TestingAgent(tools=tools))

wf_orch = OrchestratorComponent(wf_registry)
wf_app.registry.register(wf_orch)


# --- Application lifecycle ---

@asynccontextmanager
async def lifespan(app: FastAPI):
    secret = os.getenv("JARVIS_SECRET_KEY", "")
    if secret in ("", "change-me-in-production"):
        raise RuntimeError(
            "JARVIS_SECRET_KEY is not set or is default. "
            "Generate: python -c \"import secrets; print(secrets.token_urlsafe(32))\" "
            "and add to .env: JARVIS_SECRET_KEY=<string>"
        )

    if os.getenv("JARVIS_AUTH_DISABLED", "0") == "1":
        if os.getenv("JARVIS_ENV", "development") == "production":
            raise RuntimeError(
                "JARVIS_AUTH_DISABLED=1 is forbidden in production!"
            )
        print("WARN: JARVIS_AUTH_DISABLED=1 - auth disabled (test only)")

    if not get_password():
        print("WARN: JARVIS_PASSWORD is not set - all requests will be rejected.")

    await wf_app.start()
    await websocket_manager.start()

    yield

    await websocket_manager.stop()
    await wf_app.stop()


app = FastAPI(title="J.A.R.V.I.S Dashboard", lifespan=lifespan)


# Middleware order (Starlette LIFO): Auth first, Session second
app.add_middleware(AuthMiddleware)
app.add_middleware(
    SessionMiddleware,
    secret_key=get_session_secret_key(),
    session_cookie="jarvis_session",
    max_age=7 * 24 * 3600,
    same_site="lax",
    https_only=get_session_cookie_secure(),
)


# --- Models ---

class ToolRunRequest(BaseModel):
    arguments: dict = {}


class LoginRequest(BaseModel):
    password: str


# --- Auth ---

@app.get("/login", response_class=HTMLResponse)
async def get_login_page():
    html_path = Path(__file__).parent / "login.html"
    return html_path.read_text(encoding="utf-8")


@app.post("/api/auth/login")
async def login(payload: LoginRequest, request: Request):
    client_ip = request.client.host if request.client else "unknown"

    allowed, retry_after, authenticated = login_limiter.attempt(
        client_ip,
        lambda: check_password(payload.password),
    )

    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Too many attempts. Try again in {retry_after} seconds.",
            headers={"Retry-After": str(retry_after)},
        )

    if not authenticated:
        raise HTTPException(
            status_code=401,
            detail="Invalid password",
        )

    request.session[SESSION_KEY] = True

    return {"status": "ok"}


@app.post("/api/auth/logout")
async def logout(request: Request):
    request.session.clear()
    return {"status": "ok"}


# --- Dashboard & data ---

@app.get("/", response_class=HTMLResponse)
async def get_dashboard():
    html_path = Path(__file__).parent / "index.html"
    return html_path.read_text(encoding="utf-8")


@app.get("/api/tasks")
async def get_tasks():
    tasks = kb.list_recent(limit=50)
    return {
        "tasks": [
            {
                "task_id": t.task_id,
                "agent": t.agent,
                "description": mask_secrets(t.description),
                "success": t.success,
                "error": mask_secrets(t.error),
                "created_at": t.created_at.isoformat(),
            }
            for t in tasks
        ]
    }


@app.get("/api/tools")
async def get_tools():
    return {"tools": list(tools.names())}


@app.post("/api/tools/{tool_name}")
async def run_tool(tool_name: str, payload: ToolRunRequest):
    try:
        tools.get(tool_name)
    except KeyError:
        raise HTTPException(
            status_code=404,
            detail=f"Tool '{tool_name}' not found",
        )

    result = await tools.execute(
        ToolRequest(
            name=tool_name,
            arguments=payload.arguments,
            context={"source": "web_dashboard"},
        )
    )

    return {
        "tool": result.tool,
        "success": result.success,
        "output": mask_sensitive_data(jsonable_encoder(result.output)),
        "error": mask_secrets(result.error),
    }


@app.get("/api/usage/stats")
async def get_usage_stats(days: int = 7):
    return {
        "days": days,
        "total_cost_usd": round(token_tracker.total_cost(days=days), 6),
        "total_tokens": token_tracker.total_tokens(days=days),
        "by_agent": token_tracker.stats_by_agent(days=days),
    }


# --- System monitoring ---

@app.get("/api/system/stats")
def get_system_stats():
    try:
        disk_percent = psutil.disk_usage(os.path.abspath(os.sep)).percent
    except Exception:
        disk_percent = None

    return {
        "os": system_info.get_os(),
        "os_version": system_info.get_os_version(),
        "machine": system_info.get_machine(),
        "processor": system_info.get_processor(),
        "username": system_info.get_username(),
        "cpu_usage_percent": system_info.get_cpu_usage(),
        "ram_total_gb": system_info.get_ram_total(),
        "ram_available_gb": system_info.get_ram_available(),
        "ram_usage_percent": system_info.get_ram_usage(),
        "disk_usage_percent": disk_percent,
        "disk_info": system_info.get_disk_info(),
    }


# --- Approvals ---

@app.get("/api/approvals")
async def get_approvals():
    pending = approval_system.list_pending()
    return {
        "pending": [
            {
                "request_id": p.request_id,
                "reason": mask_secrets(p.reason),
                "step_id": p.step_id,
            }
            for p in pending
        ]
    }


def _require_owner_session(request: Request) -> None:
    if is_auth_disabled():
        return

    if request.session.get(SESSION_KEY) is not True:
        raise HTTPException(
            status_code=403,
            detail="Owner session required",
        )


@app.post("/api/approvals/{request_id}/grant")
async def grant_approval(request_id: str, http_request: Request):
    _require_owner_session(http_request)
    request = approval_system.get(request_id)

    if request is None:
        raise HTTPException(
            status_code=404,
            detail="Approval request not found",
        )

    previous_decision = request.decision
    approval_system.grant(request_id)

    if request.decision != previous_decision:
        await wf_app.event_bus.publish(
            Event(
                name=(
                    EventType.APPROVAL_GRANTED.value
                    if request.decision.value == "granted"
                    else EventType.APPROVAL_REJECTED.value
                ),
                payload={
                    "request_id": request_id,
                    "step_id": request.step_id,
                    "reason": request.reason,
                },
                source="approval_api",
            )
        )

    return {"status": request.decision.value, "request_id": request_id}


@app.post("/api/approvals/{request_id}/reject")
async def reject_approval(request_id: str, http_request: Request):
    _require_owner_session(http_request)
    request = approval_system.get(request_id)

    if request is None:
        raise HTTPException(
            status_code=404,
            detail="Approval request not found",
        )

    previous_decision = request.decision
    approval_system.reject(request_id)

    if request.decision != previous_decision:
        await wf_app.event_bus.publish(
            Event(
                name=EventType.APPROVAL_REJECTED.value,
                payload={
                    "request_id": request_id,
                    "step_id": request.step_id,
                    "reason": request.reason,
                },
                source="approval_api",
            )
        )

    return {"status": request.decision.value, "request_id": request_id}

# --- Workflows ---

@app.post("/api/workflows/demo")
async def run_demo_workflow():
    engine = WorkflowEngine(
        wf_orch.orchestrator,
        knowledge_base=kb,
        feedback_store=feedback_store,
        event_bus=wf_app.event_bus,
    )

    workflow = Workflow(
        workflow_id="DEMO-WF-001",
        steps=[
            WorkflowStep(
                agent_name="Architect Agent",
                task=AgentTask(
                    task_id="ARCH-DEMO",
                    description="Scan project structure",
                    context={"arguments": {"root": "."}},
                ),
            ),
            WorkflowStep(
                agent_name="Developer Agent",
                task=AgentTask(
                    task_id="DEV-DEMO",
                    description="Check syntax of main.py",
                    context={"arguments": {"path": "main.py"}},
                ),
                depends_on=("ARCH-DEMO",),
            ),
            WorkflowStep(
                agent_name="Security Agent",
                task=AgentTask(
                    task_id="SEC-DEMO",
                    description="Analyze impact of main.py",
                    context={"arguments": {"root": ".", "changed": "main.py"}},
                ),
                depends_on=("DEV-DEMO",),
            ),
        ],
    )

    result = await engine.run(workflow)
    return mask_sensitive_data(jsonable_encoder(result.to_dict()))


async def _run_approval_workflow():
    engine = WorkflowEngine(
    wf_orch.orchestrator,
    knowledge_base=kb,
    approval_system=approval_system,
    feedback_store=feedback_store,
    event_bus=wf_app.event_bus,
)

    workflow = Workflow(
        workflow_id="APPROVAL-WF-001",
        steps=[
            WorkflowStep(
                agent_name="Developer Agent",
                task=AgentTask(
                    task_id="APPROVE-DEMO",
                    description="Critical file modification (requires approval)",
                    context={"arguments": {"path": "main.py"}},
                ),
                requires_approval=True,
            ),
        ],
    )

    result = await engine.run(workflow)
    print(
        f"Workflow finished: success={result.success}, error={mask_secrets(result.error)}"
    )


@app.post("/api/workflows/approval-demo")
async def run_approval_workflow(background_tasks: BackgroundTasks):
    background_tasks.add_task(_run_approval_workflow)
    return {
        "status": "started",
        "message": "Workflow started. Wait for approval request.",
    }


# --- WebSocket ---

@app.websocket("/ws/events")
async def websocket_events(websocket: WebSocket):
    if not is_auth_disabled():
        session = websocket.scope.get("session", {})
        api_key = websocket.headers.get("x-api-key")

        authenticated = bool(session.get(SESSION_KEY))

        if api_key:
            client_ip = (
                websocket.client.host if websocket.client else None
            )
            authenticated = get_api_key_store().verify(
                api_key,
                client_ip=client_ip,
            )

        if not authenticated:
            await websocket.close(code=1008)
            return

    await websocket_manager.connect(websocket)

    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        await websocket_manager.disconnect(websocket)
# ============================================================
# #Дэшборд: агенты + команда JARVIS
# ============================================================

class CommandRequest(BaseModel):
    text: str


_jarvis_instance = None


def _get_jarvis():
    """Ленивая инициализация JarvisEngine (чтобы не грузить при старте)."""
    global _jarvis_instance
    if _jarvis_instance is None:
        from jarvis.core.engine import JarvisEngine
        _jarvis_instance = JarvisEngine(tools=tools)
    return _jarvis_instance


@app.get("/api/agents/status")
async def get_agents_status():
    """Статусы зарегистрированных агентов (для дашборда)."""
    result = []
    for agent in wf_registry:
        state = agent.state.value if hasattr(agent, "state") else "unknown"
        label = {
            "running": "Готов",
            "ready": "Готов",
            "stopped": "Остановлен",
            "created": "Создан",
            "failed": "Ошибка",
        }.get(state, state)
        result.append({
            "name": agent.metadata.name,
            "description": agent.metadata.description,
            "state": state,
            "label": label,
        })
    return {"agents": result}


@app.post("/api/command")
async def run_command(payload: CommandRequest):
    """Выполняет текстовую команду через JarvisEngine (для командной строки дашборда)."""
    try:
        jarvis = _get_jarvis()
        outcome = await jarvis.async_process_command_result(payload.text)
        return {
            "success": outcome.success,
            "response": mask_secrets(str(outcome.response)),
            "error": mask_secrets(outcome.error),
            "recognized": outcome.recognized,
            "exit_requested": outcome.exit_requested,
        }
    except Exception as exc:
        return {
            "success": False,
            "response": mask_secrets(str(exc)),
            "error": mask_secrets(str(exc)),
            "recognized": False,
            "exit_requested": False,
        }


# ============================================================
# Dashboard views: logs + settings summary
# ============================================================

@app.get("/api/logs")
async def get_logs(lines: int = 200):
    """Last N lines from logs/jarvis.log (masked secrets)."""
    from development_manager.core.secret_masker import mask_secrets
    if lines < 1:
        lines = 1
    if lines > 1000:
        lines = 1000
    log_file = Path("logs") / "jarvis.log"
    if not log_file.is_file():
        return {"logs": [], "count": 0, "path": str(log_file)}
    try:
        content = log_file.read_text(encoding="utf-8", errors="replace")
        last = content.splitlines()[-lines:]
        return {
            "logs": [mask_secrets(line) for line in last],
            "count": len(last),
            "path": str(log_file),
        }
    except Exception as e:
        return {"logs": [], "count": 0, "error": mask_secrets(str(e))}


@app.get("/api/settings/summary")
async def get_settings_summary():
    """Masked settings summary (no secrets)."""
    return {
        "app_name": "J.A.R.V.I.S.",
        "version": "0.1.0",
        "environment": os.getenv("JARVIS_ENV", "development"),
        "auth_enabled": not is_auth_disabled(),
        "telegram_configured": bool(os.getenv("TELEGRAM_BOT_TOKEN")),
        "deepseek_configured": bool(os.getenv("DEEPSEEK_API_KEY")),
        "github_configured": bool(os.getenv("GITHUB_TOKEN")),
        "daily_budget_usd": os.getenv("JARVIS_DAILY_LLM_BUDGET_USD", "5.0"),
        "tools_count": len(tools.names()),
    }

@app.get("/bg.jpg")
async def get_bg():
    """Фоновое изображение для дашборда (Iron Man)."""
    bg = Path(__file__).parent / "bg.jpg"
    if not bg.is_file():
        raise HTTPException(status_code=404, detail="bg.jpg not found")
    return FileResponse(bg)

if __name__ == "__main__":
    import uvicorn

    print("Starting web dashboard at http://127.0.0.1:8000")
    uvicorn.run(app, host="127.0.0.1", port=8000)


