from __future__ import annotations

from development_manager.learning.metrics import (
    MetricsCalculator,
)


class ToolRecommender:
    """Рекомендует tool по описанию задачи на основе истории.

    Использует MetricsCalculator.best_tool_for, который смотрит
    в KnowledgeBase + FeedbackStore и возвращает tool с лучшей
    correctness_rate для похожих задач.
    """

    def __init__(
        self,
        metrics: MetricsCalculator,
        min_word_length: int = 3,
    ) -> None:
        self._metrics = metrics
        self._min_word_length = min_word_length

    def recommend(
        self,
        task_description: str,
        agent_name: str | None = None,
    ) -> str | None:
        if not task_description.strip():
            return None

        words = self._extract_words(task_description)

        for word in words:
            tool = self._metrics.best_tool_for(word)
            if tool is not None:
                return tool

        return None

    def _extract_words(self, text: str) -> list[str]:
        words: list[str] = []

        for raw in text.lower().split():
            word = raw.strip(".,!?:;\"'()[]{}«»")
            if len(word) < self._min_word_length:
                continue
            words.append(word)

        return words