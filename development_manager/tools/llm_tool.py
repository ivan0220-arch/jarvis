from __future__ import annotations

import math

from development_manager.core.tool import (
    Tool,
    ToolRequest,
    ToolResult,
)


class LLMTool(Tool):
    """LLM execution with optional OpenAI support."""

    name = "llm"

    def __init__(
        self,
        adapter,
        tracker=None,
        daily_budget_usd: float | None = None,
        *,
        openai_adapter=None,
        openai_pricing: tuple[float, float] | None = None,
        default_pricing: tuple[float, float] | None = None,
    ) -> None:
        self._adapter = adapter
        self._tracker = tracker
        self._daily_budget_usd = daily_budget_usd

        self._openai_adapter = openai_adapter
        self._openai_pricing = openai_pricing
        self._default_pricing = default_pricing
        self._openai_blocked = False

        for pricing in (openai_pricing, default_pricing):
            if pricing is None:
                continue

            if (
                not isinstance(pricing, tuple)
                or len(pricing) != 2
                or any(
                    isinstance(rate, bool)
                    or not isinstance(rate, (float, int))
                    or not math.isfinite(rate)
                    or rate <= 0
                    for rate in pricing
                )
            ):
                raise ValueError("Invalid OpenAI pricing")


    def accepts_route(
        self,
        provider: str,
        adapter,
        *,
        require_reservation: bool,
    ) -> bool:
        if provider == "default":
            configured = self._adapter
            pricing = self._default_pricing
        elif provider == "openai":
            configured = self._openai_adapter
            pricing = self._openai_pricing
        else:
            return False

        if configured is None or configured is not adapter:
            return False

        if require_reservation:
            return pricing is not None

        return pricing is None and self._tracker is None

    def _failure(self, error):
        return ToolResult(
            tool=self.name,
            success=False,
            error=error,
        )

    async def run(self, request: ToolRequest) -> ToolResult:
        prompt = request.arguments.get("prompt")

        if not prompt:
            return self._failure(
                "argument 'prompt' is required"
            )

        provider = request.arguments.get(
            "provider", "default"
        )

        is_openai = provider == "openai"

        if provider == "default":
            adapter = self._adapter

        elif is_openai:
            adapter = self._openai_adapter

            if adapter is None:
                return self._failure(
                    "OpenAI provider is not configured"
                )

            if self._openai_blocked:
                return self._failure(
                    "OpenAI blocked after accounting failure"
                )

            if (
                self._tracker is None
                or self._openai_pricing is None
                or self._daily_budget_usd is None
                or isinstance(self._daily_budget_usd, bool)
                or not isinstance(
                    self._daily_budget_usd,
                    (int, float),
                )
                or not math.isfinite(
                    self._daily_budget_usd
                )
                or self._daily_budget_usd <= 0
            ):
                return self._failure(
                    "OpenAI budget and pricing are required"
                )

        else:
            return self._failure(
                "Unknown LLM provider"
            )

        pricing_rates = (
            self._openai_pricing
            if is_openai
            else self._default_pricing
        )

        uses_reservation = pricing_rates is not None

        if uses_reservation:
            if (
                self._openai_blocked
                or self._tracker is None
                or isinstance(self._daily_budget_usd, bool)
                or not isinstance(
                    self._daily_budget_usd, (int, float)
                )
                or not math.isfinite(self._daily_budget_usd)
                or self._daily_budget_usd <= 0
            ):
                return self._failure(
                    "Cloud budget unavailable"
                )

        if (
            self._tracker is not None
            and self._daily_budget_usd is not None
        ):
            spent = self._tracker.total_cost(days=1)

            if spent >= self._daily_budget_usd:
                return self._failure(
                    f"Daily budget "
                    f"${self._daily_budget_usd:.2f} exceeded "
                    f"(spent ${spent:.4f}). Try again tomorrow."
                )

        system = request.context.get(
            "instructions", ""
        )

        reservation_id = None

        if uses_reservation:
            try:
                estimated_cost = adapter.estimate_cost(
                    prompt,
                    system,
                    pricing_rates,
                )

                reservation_id = self._tracker.reserve(
                    estimated_cost,
                    self._daily_budget_usd,
                )

            except Exception:
                return self._failure(
                    "Cloud budget reservation failed"
                )

            if reservation_id is None:
                return self._failure(
                    "Insufficient budget for cloud request"
                )

        try:
            response = await adapter.complete(
                prompt=prompt,
                system=system,
            )

        except Exception as exc:
            if is_openai:
                return self._failure(
                    "OpenAI request failed"
                )

            return self._failure(
                f"{type(exc).__name__}: {exc}"
            )

        if self._tracker is not None:
            try:
                pricing = {}

                if uses_reservation:
                    pricing["pricing_override"] = pricing_rates

                    pricing["reservation_id"] = (
                        reservation_id
                    )

                self._tracker.record(
                    agent=request.context.get(
                        "agent", "unknown"
                    ),
                    model=response.model,
                    tokens_in=response.tokens_in,
                    tokens_out=response.tokens_out,
                    task_id=request.context.get(
                        "task_id", ""
                    ),
                    **pricing,
                )

            except Exception:
                if uses_reservation:
                    self._openai_blocked = True

                    return self._failure(
                        "OpenAI usage accounting failed"
                    )

        return ToolResult(
            tool=self.name,
            success=True,
            output={
                "text": response.text,
                "model": response.model,
                "tokens_in": response.tokens_in,
                "tokens_out": response.tokens_out,
            },
        )
