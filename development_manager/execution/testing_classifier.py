import re

from dataclasses import dataclass

from development_manager.execution.testing_registry import TestRegistry
from development_manager.execution.testing_profiles import (
    TestPlatform,
    TestCategory,
)


@dataclass(frozen=True, slots=True)
class TestProfileSuggestion:
    path: str
    sha256: str
    platform: TestPlatform | None
    category: TestCategory
    platform_reason: str
    category_reason: str


def suggest_profiles(registry):
    if type(registry) is not TestRegistry:
        raise TypeError("Invalid test registry")

    result = []

    for record in registry.records:
        name = record.path.rsplit("/", 1)[-1].casefold()
        words = set(re.findall(r"[a-z0-9]+", name))

        platform = None
        platform_reason = "Requires verification"

        if (
            words & {"windows", "wsl", "podman"}
            or {"linux", "worker"} <= words
        ):
            platform = TestPlatform.WINDOWS
            platform_reason = "Possible Windows host integration"

        rules = (
            (TestCategory.PERFORMANCE, {"performance", "benchmark"}),
            (TestCategory.SECURITY, {"security", "auth", "approval"}),
            (TestCategory.RECOVERY, {"recovery", "rollback", "restart", "guardian", "crash"}),
            (TestCategory.SYSTEM, {"system", "e2e"}),
            (TestCategory.INTEGRATION, {"integration", "real", "managed"}),
        )

        category = TestCategory.UNIT
        category_reason = "Unverified default"

        for candidate, markers in rules:
            matched = words & markers

            if matched:
                category = candidate
                category_reason = ", ".join(sorted(matched))
                break

        result.append(TestProfileSuggestion(
            record.path, record.sha256,
            platform, category,
            platform_reason, category_reason,
        ))

    return tuple(result)
