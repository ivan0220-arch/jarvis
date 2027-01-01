import asyncio
import re

from development_manager.core.tool import Tool, ToolResult
from development_manager.knowledge.error_registry import ErrorRegistry
from development_manager.knowledge.experience_retrieval import (
    ExperienceRetrievalManager,
)


class LearningExperienceTool(Tool):
    name = "learning_experience_search"
    MAX_RESULTS = 32

    def __init__(self, registry, retrieval):
        if type(registry) is not ErrorRegistry:
            raise TypeError("Invalid error registry")

        if type(retrieval) is not ExperienceRetrievalManager:
            raise TypeError("Invalid experience retrieval manager")

        self._registry = registry
        self._retrieval = retrieval

    def _search(self, error_id):
        error = self._registry.get(error_id)

        if error is None:
            return ToolResult(
                self.name, False, error="Unknown error identity"
            )

        result = self._retrieval.search(error)

        return ToolResult(
            self.name, True,
            output={
                "error_id": error_id,
                "exact_matches": len(result.exact),
                "related_matches": len(result.related),
                "positive_matches": len(result.positive),
                "negative_matches": len(result.negative),
                "conflict_count": len(result.conflicts),
                "truncated": len(result.matches) > self.MAX_RESULTS,
                "matches": [
                    {
                        "experience_id": item.experience.experience_id,
                        "correction_id": item.correction.correction_id,
                        "candidate_digest": item.correction.candidate_digest,
                        "outcome": item.experience.outcome.value,
                        "exact": item.exact,
                        "conflicting": item.context_key in result.conflicts,
                    }
                    for item in result.matches[:self.MAX_RESULTS]
                ],
                "automatic_apply_allowed": False,
            },
        )

    async def run(self, request):
        if type(request.arguments) is not dict or set(
            request.arguments
        ) != {"error_id"}:
            return ToolResult(
                self.name, False, error="Invalid search arguments"
            )

        error_id = request.arguments["error_id"]

        if type(error_id) is not str or not re.fullmatch(
            r"[a-f0-9]{32}", error_id
        ):
            return ToolResult(
                self.name, False, error="Invalid error identity"
            )

        try:
            return await asyncio.to_thread(self._search, error_id)

        except Exception:
            return ToolResult(
                self.name, False, error="Experience search failed"
            )
