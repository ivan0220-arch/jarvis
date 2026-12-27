from __future__ import annotations

import json
import re

from dataclasses import dataclass
from enum import StrEnum
from threading import RLock

from development_manager.core.secret_masker import mask_secrets


class ModelContextError(ValueError):
    pass


class ContextRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


@dataclass(frozen=True, slots=True)
class ContextMessage:
    role: ContextRole
    content: str
    model_id: str | None = None


@dataclass(frozen=True, slots=True)
class ContextSnapshot:
    task_id: str
    task: str
    messages: tuple[ContextMessage, ...] = ()
    revision: int = 0


@dataclass(frozen=True, slots=True)
class ContextPrompt:
    text: str
    revision: int
    omitted_messages: int


class ModelContextManager:
    def __init__(
        self,
        *,
        max_contexts: int = 128,
        max_messages: int = 100,
        max_context_chars: int = 60000,
        max_message_chars: int = 16000,
    ):
        for value in (
            max_contexts, max_messages,
            max_context_chars, max_message_chars,
        ):
            if type(value) is not int or value < 1:
                raise ValueError("Invalid context limit")

        self._max_contexts = max_contexts
        self._max_messages = max_messages
        self._max_context_chars = max_context_chars
        self._max_message_chars = max_message_chars

        self._contexts: dict[str, ContextSnapshot] = {}
        self._lock = RLock()

    @staticmethod
    def _validate_id(task_id):
        if not isinstance(task_id, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", task_id
        ):
            raise ModelContextError("Invalid task ID")

    def _sanitize(self, text, limit):
        if not isinstance(text, str) or not text.strip():
            raise ModelContextError("Invalid context content")

        if len(text) > limit:
            raise ModelContextError("Context message too large")

        try:
            result = mask_secrets(text)
        except Exception:
            raise ModelContextError("Context masking failed") from None

        if not isinstance(result, str) or len(result) > limit:
            raise ModelContextError("Invalid sanitized content")

        return result

    def create(self, task_id: str, task: str) -> ContextSnapshot:
        self._validate_id(task_id)

        task = self._sanitize(
            task, min(self._max_message_chars, self._max_context_chars)
        )

        with self._lock:
            if task_id in self._contexts:
                raise ModelContextError("Context already exists")

            if len(self._contexts) >= self._max_contexts:
                raise ModelContextError("Context capacity exceeded")

            snapshot = ContextSnapshot(task_id, task)
            self._contexts[task_id] = snapshot

            return snapshot

    def get(self, task_id: str) -> ContextSnapshot:
        self._validate_id(task_id)

        with self._lock:
            if task_id not in self._contexts:
                raise ModelContextError("Context not found")

            return self._contexts[task_id]

    def append(
        self,
        task_id: str,
        role: ContextRole,
        content: str,
        *,
        model_id: str | None = None,
        expected_revision: int | None = None,
        expected_snapshot: ContextSnapshot | None = None,
    ) -> ContextSnapshot:
        if not isinstance(role, ContextRole):
            raise ModelContextError("Invalid context role")

        if expected_revision is not None and (
            type(expected_revision) is not int
            or expected_revision < 0
        ):
            raise ModelContextError("Invalid context revision")

        content = self._sanitize(content, self._max_message_chars)

        if model_id is not None:
            model_id = self._sanitize(model_id, 256)

        with self._lock:
            current = self.get(task_id)
            if expected_snapshot is not None and current is not expected_snapshot:
                raise ModelContextError("Context snapshot conflict")


            if (
                expected_revision is not None
                and current.revision != expected_revision
            ):
                raise ModelContextError("Context revision conflict")

            messages = current.messages + (
                ContextMessage(role, content, model_id),
            )

            if len(messages) > self._max_messages:
                raise ModelContextError("Context message limit exceeded")

            size = len(current.task) + sum(
                len(item.content) + len(item.model_id or "")
                for item in messages
            )

            if size > self._max_context_chars:
                raise ModelContextError("Context size limit exceeded")

            updated = ContextSnapshot(
                task_id=current.task_id,
                task=current.task,
                messages=messages,
                revision=current.revision + 1,
            )

            self._contexts[task_id] = updated

            return updated

    def remove(self, task_id: str) -> None:
        with self._lock:
            self.get(task_id)
            del self._contexts[task_id]

    def build_prompt(
        self,
        task_id: str,
        *,
        max_chars: int = 60000,
    ) -> ContextPrompt:
        if type(max_chars) is not int or max_chars < 1:
            raise ModelContextError("Invalid prompt limit")

        snapshot = self.get(task_id)

        history = [
            {
                "role": item.role.value,
                "content": item.content,
                "model_id": item.model_id,
            }
            for item in snapshot.messages
        ]

        omitted = 0

        while True:
            text = json.dumps(
                {
                    "task": snapshot.task,
                    "history": history[omitted:],
                    "omitted_messages": omitted,
                },
                ensure_ascii=False,
                separators=(",", ":"),
            )

            if len(text) <= max_chars:
                return ContextPrompt(
                    text=text,
                    revision=snapshot.revision,
                    omitted_messages=omitted,
                )

            if omitted >= len(history):
                raise ModelContextError("Task exceeds prompt limit")

            omitted += 1
