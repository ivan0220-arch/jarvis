from __future__ import annotations

import math
import os

import httpx

from development_manager.intelligence.model_adapter import (
    ModelAdapter,
    ModelResponse,
)

from development_manager.core.secret_masker import (
    mask_secrets,
)


class OpenAIAdapter(ModelAdapter):
    name = "openai"

    API_URL = "https://api.openai.com/v1/responses"

    def __init__(
        self,
        model: str | None = None,
        timeout: float = 120.0,
        max_output_tokens: int = 4096,
        max_input_chars: int = 120000,
    ) -> None:
        self.api_key = os.getenv(
            "OPENAI_API_KEY", ""
        ).strip()

        if not self.api_key:
            raise RuntimeError(
                "OPENAI_API_KEY is not configured"
            )

        if any(
            not 33 <= ord(char) <= 126
            for char in self.api_key
        ):
            raise ValueError("Invalid OpenAI API key")

        if model is None:
            model = os.getenv("OPENAI_MODEL", "")

        if not isinstance(model, str) or not model.strip():
            raise ValueError("OPENAI_MODEL is not configured")

        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
        ):
            raise ValueError("Invalid timeout")

        try:
            timeout = float(timeout)

        except (ValueError, OverflowError):
            raise ValueError("Invalid timeout") from None

        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("Invalid timeout")

        for value in (max_output_tokens, max_input_chars):
            if type(value) is not int or value <= 0:
                raise ValueError("Invalid request limit")

        self.model = model.strip()
        self.timeout = timeout
        self.max_output_tokens = max_output_tokens
        self.max_input_chars = max_input_chars

    def _sanitize(self, text: str) -> str:
        text = text.replace(self.api_key, "***")

        return mask_secrets(text)

    def estimate_cost(
        self,
        prompt: str,
        system: str,
        pricing: tuple[float, float],
    ) -> float:
        if not isinstance(prompt, str):
            raise ValueError("Invalid prompt")

        if not isinstance(system, str):
            raise ValueError("Invalid system prompt")

        if len(prompt) + len(system) > self.max_input_chars:
            raise ValueError("OpenAI input exceeds limit")

        input_estimate = (
            len(self._sanitize(prompt).encode("utf-8"))
            + len(self._sanitize(system).encode("utf-8"))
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

        if len(prompt) + len(system) > self.max_input_chars:
            raise ValueError("OpenAI input exceeds limit")

        payload = {
            "model": self.model,
            "input": self._sanitize(prompt),
            "max_output_tokens": self.max_output_tokens,
            "store": False,
        }

        if system:
            payload["instructions"] = self._sanitize(system)

        try:
            async with httpx.AsyncClient(
                timeout=self.timeout,
                follow_redirects=False,
            ) as client:
                response = await client.post(
                    self.API_URL,
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )

        except httpx.TimeoutException:
            raise RuntimeError(
                "OpenAI API request timed out"
            ) from None

        except httpx.HTTPError:
            raise RuntimeError(
                "OpenAI API connection failed"
            ) from None

        errors = {
            401: "OpenAI: invalid API key (401)",
            403: "OpenAI: access denied (403)",
            429: "OpenAI: rate limit or quota exceeded (429)",
        }

        if response.status_code in errors:
            raise RuntimeError(errors[response.status_code])

        if not 200 <= response.status_code < 300:
            raise RuntimeError(
                f"OpenAI API error ({response.status_code})"
            )

        try:
            data = response.json()

        except ValueError:
            raise RuntimeError(
                "OpenAI returned invalid JSON"
            ) from None

        if not isinstance(data, dict):
            raise RuntimeError("Invalid OpenAI response")

        if data.get("status") != "completed":
            raise RuntimeError(
                "OpenAI response was not completed"
            )

        output = data.get("output")

        if not isinstance(output, list):
            raise RuntimeError("Invalid OpenAI output")

        texts = []

        for item in output:
            if not isinstance(item, dict):
                raise RuntimeError("Invalid OpenAI output item")

            if item.get("type") != "message":
                continue

            if item.get("role") != "assistant":
                raise RuntimeError("Invalid OpenAI message role")

            content = item.get("content")

            if not isinstance(content, list):
                raise RuntimeError("Invalid OpenAI content")

            for part in content:
                if not isinstance(part, dict):
                    raise RuntimeError("Invalid OpenAI content item")

                if part.get("type") == "refusal":
                    raise RuntimeError(
                        "OpenAI declined the request"
                    )

                if part.get("type") == "output_text":
                    text = part.get("text")

                    if not isinstance(text, str):
                        raise RuntimeError("Invalid OpenAI text")

                    texts.append(text)

        if not texts:
            raise RuntimeError("OpenAI returned no text")

        usage = data.get("usage")

        if not isinstance(usage, dict):
            raise RuntimeError("Invalid OpenAI token usage")

        tokens_in = usage.get("input_tokens")
        tokens_out = usage.get("output_tokens")

        if (
            type(tokens_in) is not int
            or type(tokens_out) is not int
            or tokens_in < 0
            or tokens_out < 0
        ):
            raise RuntimeError("Invalid OpenAI token counts")

        model = data.get("model")

        if not isinstance(model, str) or not model.strip():
            raise RuntimeError("Invalid OpenAI model")

        return ModelResponse(
            text=self._sanitize("\n".join(texts)),
            model=model,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
        )
