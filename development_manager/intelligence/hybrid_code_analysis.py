from __future__ import annotations

import hashlib
import json

from dataclasses import dataclass

from development_manager.core.tool import (
    ToolRegistry,
    ToolRequest,
)

from development_manager.core.secret_masker import (
    mask_secrets,
)

from development_manager.intelligence.code_analysis_report import (
    CodeAnalysisReport,
)

from development_manager.security.approval_system import (
    ApprovalSystem,
    ApprovalDecision,
)


class HybridAnalysisError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class HybridAnalysisContext:
    prompt: str
    aliases: tuple[tuple[str, str], ...]

    @property
    def digest(self):
        return hashlib.sha256(
            self.prompt.encode("utf-8")
        ).hexdigest()


@dataclass(frozen=True, slots=True)
class HybridAnalysisResult:
    success: bool
    advice: str | None = None
    model: str | None = None
    error: str | None = None
    tokens_in: int = 0
    tokens_out: int = 0
    aliases: tuple[tuple[str, str], ...] = ()


class HybridCodeAnalysisService:
    SYSTEM_PROMPT = (
        "You are a senior software architecture reviewer. "
        "Analyze only the supplied anonymized metrics. "
        "Identify architecture risks, dependency cycles, "
        "complexity problems and testing priorities. "
        "Refer to modules only by their supplied IDs. "
        "Distinguish observations from hypotheses. "
        "Do not claim to have inspected source code. "
        "Return recommendations in Russian. "
        "Do not execute actions or modify files."
    )

    def __init__(
        self,
        tools: ToolRegistry,
        *,
        approval_timeout: float = 120.0,
        max_context_chars: int = 60000,
    ):
        if (
            type(max_context_chars) is not int
            or max_context_chars < 1
        ):
            raise ValueError("Invalid context limit")

        self._tools = tools
        self.max_context_chars = max_context_chars

        self.approval_system = ApprovalSystem(
            default_timeout=approval_timeout,
            auto_approve=False,
        )

    def prepare(
        self,
        report: CodeAnalysisReport,
    ) -> HybridAnalysisContext:
        aliases = {
            module: f"M{index:04d}"
            for index, module in enumerate(
                sorted(report.graph.modules),
                start=1,
            )
        }

        modules = []

        for item in report.modules:
            quality_codes = []

            if item.quality is not None:
                quality_codes = sorted(
                    finding.code
                    for finding in item.quality.findings
                    if finding.code in {
                        "Q001", "Q002", "Q003",
                        "Q004", "Q005", "Q006",
                        "Q007", "Q008", "Q009",
                    }
                )

            modules.append({
                "id": aliases[item.module],
                "analysis_success": item.source.success,
                "lines": item.source.line_count,
                "symbols": len(item.source.symbols),
                "imports": len(item.imports),
                "max_complexity": (
                    item.complexity.max_complexity
                    if item.complexity is not None
                    else None
                ),
                "quality_codes": quality_codes,
            })

        payload = {
            "module_count": len(modules),
            "total_lines": report.total_lines,
            "quality_findings": report.quality_findings,
            "high_risk_findings": report.high_risk_findings,
            "failed_module_count": len(report.failed_modules),
            "modules": modules,
            "edges": [
                [aliases[source], aliases[target]]
                for source, target in report.graph.edges
            ],
            "cycles": [
                [aliases[module] for module in cycle]
                for cycle in report.graph.cycles()
            ],
            "unanalyzed_module_count": len(
                report.graph.unanalyzed_modules
            ),
            "unmapped_target_count": len(
                report.graph.unmapped_targets
            ),
        }

        prompt = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )

        if len(prompt) > self.max_context_chars:
            raise HybridAnalysisError(
                "Hybrid analysis context exceeds limit"
            )

        return HybridAnalysisContext(
            prompt=prompt,
            aliases=tuple(
                (alias, module)
                for module, alias in aliases.items()
            ),
        )

    async def analyze(
        self,
        report: CodeAnalysisReport,
    ) -> HybridAnalysisResult:
        context = self.prepare(report)

        reason = (
            "Send anonymized code analysis metrics "
            "to OpenAI GPT. "
            f"Modules: {len(context.aliases)}. "
            f"Context SHA256: {context.digest}"
        )

        try:
            decision = await self.approval_system.request(
                reason=reason,
                step_id=f"hybrid-{context.digest}",
            )

        except TimeoutError:
            return HybridAnalysisResult(
                success=False,
                error="External analysis approval timed out",
            )

        decision = getattr(
            decision, "decision", decision
        )

        if not (
            decision is True
            or decision is ApprovalDecision.GRANTED
        ):
            return HybridAnalysisResult(
                success=False,
                error="External analysis was not approved",
            )

        result = await self._tools.execute(
            ToolRequest(
                name="llm",
                arguments={
                    "provider": "openai",
                    "prompt": context.prompt,
                },
                context={
                    "agent": "Code Analysis Agent",
                    "instructions": self.SYSTEM_PROMPT,
                    "task_id": context.digest,
                },
            )
        )

        if not result.success:
            return HybridAnalysisResult(
                success=False,
                error=mask_secrets(
                    result.error or "GPT analysis failed"
                ),
            )

        output = result.output

        if (
            not isinstance(output, dict)
            or not isinstance(output.get("text"), str)
            or not isinstance(output.get("model"), str)
        ):
            return HybridAnalysisResult(
                success=False,
                error="Invalid GPT analysis response",
            )

        return HybridAnalysisResult(
            success=True,
            advice=mask_secrets(output["text"]),
            model=output["model"],
            tokens_in=output.get("tokens_in", 0),
            tokens_out=output.get("tokens_out", 0),
            aliases=context.aliases,
        )
