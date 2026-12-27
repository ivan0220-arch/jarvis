from __future__ import annotations

import math
import os

import httpx

from development_manager.intelligence.model_adapter import (
    ModelAdapter,
    ModelResponse,
)


class DeepSeekAdapter(ModelAdapter):
    """Secure adapter for the DeepSeek cloud API."""

    name = "deepseek-chat"

    ALLOWED_BASE_URLS = {
        "https://api.deepseek.com",
        "https://api.deepseek.com/v1",
    }

    def __init__(
        self,
        model: str = "deepseek-chat",
        base_url: str = "https://api.deepseek.com/v1",
        timeout: float = 60.0,
        max_output_tokens: int | None = None,
    ) -> None:
        self.api_key = os.getenv("DEEPSEEK_API_KEY", "").strip()

        if not self.api_key:
            raise RuntimeError("DEEPSEEK_API_KEY is not configured")

        if any(
            not 33 <= ord(char) <= 126
            for char in self.api_key
        ):
            raise ValueError("Invalid DeepSeek API key")

        if not isinstance(base_url, str):
            raise ValueError("Invalid DeepSeek base URL")

        base_url = base_url.rstrip("/")

        if base_url not in self.ALLOWED_BASE_URLS:
            raise ValueError("DeepSeek base URL is not allowed")

        if not isinstance(model, str) or not model.strip():
            raise ValueError("Invalid model name")

        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
        ):
            raise ValueError("Invalid timeout")

        try:
            timeout = float(timeout)
        except (OverflowError, ValueError):
            raise ValueError("Invalid timeout") from None

        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("Invalid timeout")

        if max_output_tokens is not None:
            if (
                type(max_output_tokens) is not int
                or max_output_tokens <= 0
            ):
                raise ValueError("Invalid output token limit")

        self.max_output_tokens = max_output_tokens
        self.max_input_chars = 120000

        self.model = model
        self.base_url = base_url
        self.timeout = timeout

    def estimate_cost(self, prompt, system, pricing):
        if self.max_output_tokens is None:
            raise ValueError("Output token limit required")

        if not isinstance(prompt, str):
            raise ValueError("Invalid prompt")

        if not isinstance(system, str):
            raise ValueError("Invalid system prompt")

        if len(prompt) + len(system) > self.max_input_chars:
            raise ValueError("DeepSeek input exceeds limit")

        input_estimate = (
            len(prompt.encode("utf-8"))
            + len(system.encode("utf-8"))
            + 256
        )

        input_rate, output_rate = pricing

        return (
            input_estimate * input_rate
            + self.max_output_tokens * output_rate
        ) / 1_000_000

    async def complete(
        self,
        prompt: str,
        system: str = "",
    ) -> ModelResponse:
        if not isinstance(prompt, str):
            raise ValueError("Prompt must be a string")

        if not isinstance(system, str):
            raise ValueError("System prompt must be a string")

        if (
            self.max_output_tokens is not None
            and len(prompt) + len(system) > self.max_input_chars
        ):
            raise ValueError("DeepSeek input exceeds limit")

        messages = []

        if system:
            messages.append({
                "role": "system",
                "content": system,
            })

        messages.append({
            "role": "user",
            "content": prompt,
        })

        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
        }

        if self.max_output_tokens is not None:
            payload["max_tokens"] = self.max_output_tokens

        try:
            async with httpx.AsyncClient(
                timeout=self.timeout,
                follow_redirects=False,
            ) as client:
                response = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )

        except httpx.TimeoutException:
            raise RuntimeError(
                "DeepSeek API request timed out"
            ) from None

        except httpx.HTTPError:
            raise RuntimeError(
                "DeepSeek API connection failed"
            ) from None

        if response.status_code == 401:
            raise RuntimeError(
                "DeepSeek: invalid API key (401)"
            )

        if response.status_code == 429:
            raise RuntimeError(
                "DeepSeek: rate limit (429)"
            )

        if not 200 <= response.status_code < 300:
            raise RuntimeError(
                f"DeepSeek API error ({response.status_code})"
            )

        try:
            data = response.json()
        except ValueError:
            raise RuntimeError(
                "DeepSeek returned invalid JSON"
            ) from None

        if not isinstance(data, dict):
            raise RuntimeError("Invalid DeepSeek response")

        choices = data.get("choices")

        if (
            not isinstance(choices, list)
            or not choices
            or not isinstance(choices[0], dict)
        ):
            raise RuntimeError("Invalid DeepSeek choices")

        message = choices[0].get("message")

        if not isinstance(message, dict):
            raise RuntimeError("Invalid DeepSeek message")

        content = message.get("content")

        if not isinstance(content, str):
            raise RuntimeError("Invalid DeepSeek content")

        usage = data.get("usage")

        if not isinstance(usage, dict):
            raise RuntimeError("Invalid DeepSeek token usage")

        tokens_in = usage.get("prompt_tokens")
        tokens_out = usage.get("completion_tokens")

        if (
            type(tokens_in) is not int
            or type(tokens_out) is not int
            or tokens_in < 0
            or tokens_out < 0
        ):
            raise RuntimeError("Invalid DeepSeek token counts")

        model = data.get("model", self.model)

        if not isinstance(model, str) or not model.strip():
            raise RuntimeError("Invalid DeepSeek model")

        return ModelResponse(
            text=content,
            model=model,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
        )
