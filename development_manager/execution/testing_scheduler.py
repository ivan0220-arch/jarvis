import hashlib
import json
import re

from dataclasses import dataclass, asdict

from development_manager.execution.testing_selector import (
    TestSelectionPlan,
    SelectedTestFile,
)
from development_manager.execution.testing_profiles import (
    TestPlatform,
    TestCategory,
)


@dataclass(frozen=True, slots=True)
class TestSchedule:
    plan_digest: str
    tasks: tuple[SelectedTestFile, ...]
    max_parallel: int = 1

    @property
    def case_count(self):
        return sum(len(task.node_ids) for task in self.tasks)

    @property
    def timeout_budget(self):
        return sum(task.timeout_seconds for task in self.tasks)

    @property
    def digest(self):
        return hashlib.sha256(json.dumps(
            asdict(self), sort_keys=True, separators=(",", ":")
        ).encode()).hexdigest()


class TestScheduler:
    ORDER = {
        TestCategory.UNIT: 0,
        TestCategory.SECURITY: 1,
        TestCategory.RECOVERY: 2,
        TestCategory.INTEGRATION: 3,
        TestCategory.SYSTEM: 4,
        TestCategory.PERFORMANCE: 5,
    }

    def build(self, plan, *, priority_paths=()):
        if type(plan) is not TestSelectionPlan or not plan.ready:
            raise ValueError("Selection plan not ready")

        if type(plan.files) is not tuple or not 1 <= len(plan.files) <= 1500:
            raise ValueError("Invalid schedule size")

        if type(priority_paths) is not tuple or any(
            type(path) is not str for path in priority_paths
        ):
            raise ValueError("Invalid priorities")

        if any(
            type(value) is not str
            or not re.fullmatch(r"[a-f0-9]{64}", value)
            for value in (
                plan.registry_digest,
                plan.profiles_digest,
                plan.catalog_digest,
            )
        ):
            raise ValueError("Invalid plan identity")

        paths = set()
        nodes = set()

        for task in plan.files:
            if (
                type(task) is not SelectedTestFile
                or type(task.platform) is not TestPlatform
                or task.platform is TestPlatform.BOTH
                or type(task.category) is not TestCategory
                or type(task.timeout_seconds) is not int
                or not 1 <= task.timeout_seconds <= 600
                or type(task.node_ids) is not tuple
                or not task.node_ids
                or type(task.path) is not str
                or type(task.sha256) is not str
                or not re.fullmatch(r"[a-f0-9]{64}", task.sha256)
                or task.path in paths
            ):
                raise ValueError("Invalid scheduled task")

            paths.add(task.path)

            for node in task.node_ids:
                if (
                    type(node) is not str
                    or not node.startswith(task.path + "::")
                    or len(node) > 4096
                    or any(ord(char) < 32 or ord(char) == 127 for char in node)
                    or node in nodes
                ):
                    raise ValueError("Invalid scheduled scenario")

                nodes.add(node)

        if len(nodes) > 20000:
            raise ValueError("Scenario limit exceeded")

        priority = set(priority_paths)

        if not priority <= paths:
            raise ValueError("Unknown priority path")

        ordered = tuple(sorted(
            plan.files,
            key=lambda task: (
                task.path not in priority,
                self.ORDER[task.category],
                task.path,
            ),
        ))

        return TestSchedule(plan.digest, ordered)
