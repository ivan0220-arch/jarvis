from __future__ import annotations

from collections import defaultdict

from development_manager.knowledge.feedback_store import (
    FeedbackStore,
)
from development_manager.knowledge.knowledge_base import (
    KnowledgeBase,
    TaskRecord,
)


class MetricsCalculator:
    """Статистика по агентам и tools на основе KB + feedback."""

    def __init__(
        self,
        knowledge_base: KnowledgeBase,
        feedback_store: FeedbackStore | None = None,
    ) -> None:
        self._kb = knowledge_base
        self._feedback = feedback_store

    def all_tasks(self, limit: int = 10000) -> list[TaskRecord]:
        return self._kb.list_recent(limit=limit)

    def success_rate(self, agent: str | None = None) -> float:
        tasks = self._kb.list_recent(limit=10000)

        if agent is not None:
            tasks = [t for t in tasks if t.agent == agent]

        if not tasks:
            return 0.0

        return sum(1 for t in tasks if t.success) / len(tasks)

    def task_ids_for_agent(self, agent: str) -> list[str]:
        return [
            t.task_id
            for t in self._kb.list_recent(limit=10000)
            if t.agent == agent
        ]

    def task_ids_for_tool(self, tool_name: str) -> list[str]:
        result = []
        for task in self._kb.list_recent(limit=10000):
            output = task.output
            if isinstance(output, dict) and output.get("tool") == tool_name:
                result.append(task.task_id)
        return result

    def top_failing_tools(self, limit: int = 5) -> list[tuple[str, int]]:
        counts: dict[str, int] = defaultdict(int)

        for task in self._kb.list_recent(limit=10000):
            if task.success:
                continue
            output = task.output
            if isinstance(output, dict):
                tool = output.get("tool")
                if tool:
                    counts[tool] += 1

        return sorted(
            counts.items(), key=lambda kv: kv[1], reverse=True
        )[:limit]

    def best_tool_for(self, keyword: str) -> str | None:
        keyword = keyword.lower()
        candidates: dict[str, list[str]] = defaultdict(list)

        for task in self._kb.list_recent(limit=10000):
            if keyword not in task.description.lower():
                continue
            output = task.output
            if not isinstance(output, dict):
                continue
            tool = output.get("tool")
            if not tool:
                continue
            candidates[tool].append(task.task_id)

        if not candidates:
            return None

        best_tool = None
        best_score = -1.0

        for tool, task_ids in candidates.items():
            if self._feedback is not None:
                score = self._feedback.correctness_rate(task_ids)
            else:
                # fallback: доля успешных задач по этому tool
                successes = sum(
                    1
                    for tid in task_ids
                    if (r := self._kb.get_task(tid)) and r.success
                )
                score = successes / len(task_ids)

            if score > best_score:
                best_score = score
                best_tool = tool

        return best_tool

    def feedback_average(self, agent: str | None = None) -> float:
        if self._feedback is None:
            return 0.0

        task_ids = None
        if agent is not None:
            task_ids = self.task_ids_for_agent(agent)

        return self._feedback.average_rating(task_ids=task_ids)