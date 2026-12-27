from __future__ import annotations

import math
import os

from dataclasses import dataclass

from development_manager.intelligence.llm_factory import (
    build_llm_tool,
)


def read_flag(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)

    if raw is None:
        return default

    value = raw.strip().lower()

    if value in {"1", "true", "yes", "on"}:
        return True

    if value in {"0", "false", "no", "off"}:
        return False

    raise ValueError(f"Invalid flag: {name}")


def read_positive_number(name: str) -> float:
    raw = os.getenv(name, "").strip()

    if not raw:
        raise ValueError(f"Missing configuration: {name}")

    try:
        value = float(raw)

    except ValueError:
        raise ValueError(
            f"Invalid number: {name}"
        ) from None

    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"Invalid number: {name}")

    return value


@dataclass(frozen=True, slots=True)
class LLMRuntimeConfig:
    enabled: bool = False
    deepseek_enabled: bool = False
    openai_enabled: bool = False
    daily_budget_usd: float | None = None
    openai_pricing: tuple[float, float] | None = None
    deepseek_pricing: tuple[float, float] | None = None

    @classmethod
    def from_env(cls):
        enabled = read_flag("JARVIS_LLM_ENABLED")

        if not enabled:
            return cls()

        deepseek = read_flag(
            "JARVIS_LLM_DEEPSEEK_ENABLED"
        )

        openai = read_flag(
            "JARVIS_LLM_OPENAI_ENABLED"
        )

        budget = None
        pricing = None
        deepseek_pricing = None

        if deepseek or openai:
            budget = read_positive_number(
                "JARVIS_DAILY_LLM_BUDGET_USD"
            )

        if deepseek:
            deepseek_pricing = (
                read_positive_number(
                    "DEEPSEEK_INPUT_USD_PER_MTOK"
                ),
                read_positive_number(
                    "DEEPSEEK_OUTPUT_USD_PER_MTOK"
                ),
            )

        if openai:
            pricing = (
                read_positive_number(
                    "OPENAI_INPUT_USD_PER_MTOK"
                ),
                read_positive_number(
                    "OPENAI_OUTPUT_USD_PER_MTOK"
                ),
            )

        return cls(
            enabled=True,
            deepseek_enabled=deepseek,
            openai_enabled=openai,
            daily_budget_usd=budget,
            openai_pricing=pricing,
            deepseek_pricing=deepseek_pricing,
        )

    @property
    def mode(self) -> str:
        if not self.enabled:
            return "disabled"

        if self.deepseek_enabled and self.openai_enabled:
            return "hybrid"

        if self.deepseek_enabled:
            return "deepseek"

        if self.openai_enabled:
            return "openai"

        return "local"

    def build(self, tracker=None):
        if not self.enabled:
            return None

        return build_llm_tool(
            tracker=tracker,
            enable_deepseek=self.deepseek_enabled,
            enable_openai=self.openai_enabled,
            daily_budget_usd=self.daily_budget_usd,
            openai_pricing=self.openai_pricing,
            deepseek_pricing=self.deepseek_pricing,
        )
