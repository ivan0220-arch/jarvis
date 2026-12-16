from development_manager.tools.deterministic import (
    DependencyGraphTool,
    EchoTool,
    ProjectScanTool,
    PythonSyntaxCheckTool,
    register_all_tools as _register_deterministic_tools,
)
from development_manager.tools.llm_tool import LLMTool
from development_manager.tools.time_tool import TimeTool
from development_manager.tools.scheduler_tool import SchedulerTool

__all__ = [
    "EchoTool",
    "PythonSyntaxCheckTool",
    "ProjectScanTool",
    "DependencyGraphTool",
    "TimeTool",
    "SchedulerTool",
    "LLMTool",
    "register_all_tools",
]


def register_all_tools(registry) -> None:
    """Регистрирует все базовые инструменты проекта.

    Включает в себя:
    - 4 детерминированных инструмента из deterministic.py
      (echo, python_syntax_check, project_scan, dependency_graph)
    - TimeTool (точное время и таймзоны)
    - SchedulerTool (отложенные задачи и напоминания)

    Примечание: LLMTool не регистрируется здесь, так как ему
    требуется объект ModelAdapter, который создаётся отдельно.
    """
    _register_deterministic_tools(registry)
    registry.register(TimeTool())
    registry.register(SchedulerTool())