from __future__ import annotations

from development_manager.agents.universal_agent import UniversalAgent
from development_manager.core.tool import ToolRegistry


class ReverseEngineeringAgent(UniversalAgent):
    """Агент анализа бинарников (PE, ELF, прошивки).

    ВАЖНО: только для легального исследования файлов, которые
    пользователь имеет право анализировать. Никакого исполнения.
    """

    # #197: все операции требуют approval, независимо от WorkflowStep
    requires_approval_tools = True

    def __init__(self, tools: ToolRegistry) -> None:
        super().__init__(
            name="Reverse Engineering Agent",
            description="Binary analysis, disassembly, malware research",
            instructions=(
                "You are a senior reverse engineer. "
                "Analyze binaries (PE, ELF, firmware) for structure, "
                "imports, exports, strings, suspicious API calls. "
                "NEVER execute analyzed files. NEVER modify originals. "
                "Work only in the sandbox directory. "
                "All operations require explicit human approval. "
                "Refuse analysis if file ownership is unclear."
            ),
            tools=tools,
            default_tool="binary_info",
        )