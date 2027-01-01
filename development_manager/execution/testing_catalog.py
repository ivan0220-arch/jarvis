import hashlib
import json

from dataclasses import dataclass

from development_manager.execution.testing_registry import (
    TestRegistry,
    TestRegistryError,
)
from development_manager.execution.linux_worker_protocol import unique_pairs


@dataclass(frozen=True, slots=True)
class CollectedTestCase:
    path: str
    sha256: str
    node_id: str


class CollectedTestCatalog:
    MAX_BYTES = 16 * 1024 * 1024
    MAX_CASES = 20000

    def __init__(self, registry, raw):
        if type(registry) is not TestRegistry:
            raise TypeError("Invalid registry")

        if type(raw) is not bytes or not 1 <= len(raw) <= self.MAX_BYTES:
            raise TestRegistryError("Invalid catalog size")

        try:
            data = json.loads(raw, object_pairs_hook=unique_pairs)
        except (ValueError, RecursionError):
            raise TestRegistryError("Invalid catalog JSON") from None

        if (
            type(data) is not dict
            or set(data) != {
                "version", "registry_digest", "snapshot_revision",
                "case_count", "cases",
            }
            or type(data["version"]) is not int
            or data["version"] != 1
            or data["registry_digest"] != registry.digest
            or data["snapshot_revision"] != registry.revision
            or type(data["cases"]) is not list
            or type(data["case_count"]) is not int
            or not 1 <= len(data["cases"]) <= self.MAX_CASES
            or data["case_count"] != len(data["cases"])
        ):
            raise TestRegistryError("Catalog identity mismatch")

        cases = []
        seen = set()

        for item in data["cases"]:
            if (
                type(item) is not dict
                or set(item) != {"path", "sha256", "node_id"}
                or any(type(value) is not str for value in item.values())
            ):
                raise TestRegistryError("Invalid test case")

            path = item["path"]
            node_id = item["node_id"]
            record = registry.get(path)

            if (
                record is None
                or record.sha256 != item["sha256"]
                or not node_id.startswith(path + "::")
                or len(node_id) <= len(path) + 2
                or len(node_id) > 4096
                or any(ord(char) < 32 or ord(char) == 127 for char in node_id)
                or node_id in seen
            ):
                raise TestRegistryError("Invalid case identity")

            seen.add(node_id)
            cases.append(CollectedTestCase(**item))

        self._cases = tuple(cases)
        self._registry_digest = registry.digest

        self._digest = hashlib.sha256(json.dumps(
            data, sort_keys=True, separators=(",", ":")
        ).encode()).hexdigest()

    @property
    def registry_digest(self):
        return self._registry_digest

    @property
    def cases(self):
        return self._cases

    @property
    def digest(self):
        return self._digest

    def for_file(self, path):
        return tuple(case for case in self._cases if case.path == path)
