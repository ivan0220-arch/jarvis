from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(slots=True)
class ModelResponse:
    text: str
    model: str
    tokens_in: int = 0
    tokens_out: int = 0


class ModelAdapter(ABC):
    """Унифицированный интерфейс к любой LLM.

    Реализации:
    - LocalEchoAdapter — заглушка без сети и без денег;
    - DeepSeekAdapter / OpenAIAdapter — реальные API (позже).
    """

    name: str = "model-adapter"

    @abstractmethod
    async def complete(
        self, prompt: str, system: str = ""
    ) -> ModelResponse:
        ...


class LocalEchoAdapter(ModelAdapter):
    """Детерминированный адаптер: возвращает промпт как есть.

    Нужен для тестов и работы без API-ключа.
    """

    name = "local-echo-v1"

    async def complete(
        self, prompt: str, system: str = ""
    ) -> ModelResponse:
        text = (
            f"[{self.name}] "
            f"system={system!r} | "
            f"prompt={prompt[:500]!r}"
        )
        return ModelResponse(
            text=text,
            model=self.name,
            tokens_in=len(prompt.split()),
            tokens_out=len(text.split()),
        )