from __future__ import annotations

import os

import httpx

from development_manager.intelligence.model_adapter import (
    ModelAdapter,
    ModelResponse,
)


class DeepSeekAdapter(ModelAdapter):
    """Адаптер к DeepSeek API."""

    name = "deepseek-chat"

    def __init__(
        self,
        model: str = "deepseek-chat",
        base_url: str = "https://api.deepseek.com/v1",
        timeout: float = 60.0,
    ) -> None:
        self.api_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
        if not self.api_key:
            raise RuntimeError(
                "DEEPSEEK_API_KEY не задан. Добавьте в .env: DEEPSEEK_API_KEY=sk-..."
            )
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    async def complete(self, prompt: str, system: str = "") -> ModelResponse:
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        payload = {"model": self.model, "messages": messages, "stream": False}

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
            )

        if response.status_code == 401:
            raise RuntimeError("DeepSeek: неверный API-ключ (401)")
        if response.status_code == 429:
            raise RuntimeError("DeepSeek: rate limit (429), попробуйте позже")
        response.raise_for_status()

        data = response.json()
        choice = data["choices"][0]
        usage = data.get("usage", {})

        return ModelResponse(
            text=choice["message"]["content"],
            model=data.get("model", self.model),
            tokens_in=int(usage.get("prompt_tokens", 0)),
            tokens_out=int(usage.get("completion_tokens", 0)),
        )
