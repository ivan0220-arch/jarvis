from __future__ import annotations

import math
import os

from development_manager.intelligence.model_adapter import (
    LocalEchoAdapter,
)

from development_manager.intelligence.deepseek_adapter import (
    DeepSeekAdapter,
)

from development_manager.intelligence.openai_adapter import (
    OpenAIAdapter,
)

from development_manager.tools.llm_tool import LLMTool


def build_llm_tool(
    tracker=None,
    *,
    enable_deepseek: bool = False,
    enable_openai: bool = False,
    daily_budget_usd: float | None = None,
    openai_pricing: tuple[float, float] | None = None,
    deepseek_pricing: tuple[float, float] | None = None,
) -> LLMTool:

    if (
        type(enable_deepseek) is not bool
        or type(enable_openai) is not bool
    ):
        raise ValueError("Invalid provider configuration")

    if enable_deepseek or enable_openai:
        if tracker is None:
            raise ValueError(
                "Cloud providers require usage tracking"
            )

        if (
            isinstance(daily_budget_usd, bool)
            or not isinstance(daily_budget_usd, (int, float))
            or not math.isfinite(daily_budget_usd)
            or daily_budget_usd <= 0
        ):
            raise ValueError(
                "Cloud providers require a positive budget"
            )

    if enable_openai and openai_pricing is None:
        raise ValueError(
            "OpenAI pricing must be configured"
        )

    if enable_deepseek:
        if deepseek_pricing is None:
            try:
                deepseek_pricing = (
                    float(os.environ["DEEPSEEK_INPUT_USD_PER_MTOK"]),
                    float(os.environ["DEEPSEEK_OUTPUT_USD_PER_MTOK"]),
                )

            except (KeyError, ValueError):
                raise ValueError(
                    "DeepSeek pricing must be configured"
                ) from None

        adapter = DeepSeekAdapter(
            model=os.getenv(
                "DEEPSEEK_MODEL",
                "deepseek-chat",
            ),
            max_output_tokens=4096,
        )
    else:
        adapter = LocalEchoAdapter()

    openai = (
        OpenAIAdapter()
        if enable_openai
        else None
    )

    return LLMTool(
        adapter=adapter,
        tracker=tracker,
        daily_budget_usd=daily_budget_usd,
        openai_adapter=openai,
        openai_pricing=openai_pricing,
        default_pricing=(
            deepseek_pricing if enable_deepseek else None
        ),
    )
