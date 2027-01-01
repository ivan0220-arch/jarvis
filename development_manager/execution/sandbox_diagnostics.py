from __future__ import annotations

import ast
import re
from dataclasses import dataclass


MAX_DIAGNOSTICS = 32

_TEST_ID = re.compile(
    r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*"
)


@dataclass(frozen=True, slots=True)
class SandboxTestDiagnostic:
    kind: str
    test_id: str | None = None

    def __post_init__(self):
        if self.kind not in ("failure", "error"):
            raise ValueError("Invalid diagnostic kind")

        if self.test_id is not None and (
            type(self.test_id) is not str
            or len(self.test_id) > 240
            or not _TEST_ID.fullmatch(self.test_id)
        ):
            raise ValueError("Invalid test identifier")


def trusted_test_ids(baseline, test_paths):
    result = set()

    def add(name):
        if len(name) <= 240 and _TEST_ID.fullmatch(name):
            result.add(name)

    for path in test_paths:
        source = baseline.get(path)

        if not isinstance(source, (bytes, str)):
            continue

        try:
            tree = ast.parse(source)
        except (SyntaxError, ValueError, UnicodeError):
            continue

        module = path.removesuffix(".py").replace("/", ".")

        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name.startswith("test_"):
                    add(f"{module}.{node.name}")

            elif isinstance(node, ast.ClassDef):
                if not node.name.startswith("Test"):
                    continue

                for method in node.body:
                    if isinstance(
                        method, (ast.FunctionDef, ast.AsyncFunctionDef)
                    ) and method.name.startswith("test_"):
                        add(f"{module}.{node.name}.{method.name}")

    return frozenset(result)


def parse_diagnostics(raw, trusted_ids):
    if type(raw) is not list or len(raw) > MAX_DIAGNOSTICS:
        raise ValueError("Invalid diagnostics")

    result = []

    for item in raw:
        if (
            type(item) is not dict
            or set(item) != {"kind", "test_id"}
        ):
            raise ValueError("Invalid diagnostic")

        kind = item["kind"]
        test_id = item["test_id"]

        if kind not in ("failure", "error"):
            raise ValueError("Invalid diagnostic kind")

        if test_id is not None and (
            type(test_id) is not str
            or len(test_id) > 240
        ):
            raise ValueError("Invalid test identifier")

        if test_id not in trusted_ids:
            test_id = None

        diagnostic = SandboxTestDiagnostic(kind, test_id)

        if diagnostic not in result:
            result.append(diagnostic)

    return tuple(result)

def selected_test_ids(path, node_ids):
    module = path.removesuffix(".py").replace("/", ".")
    prefix = path + "::"

    result = set()

    for node in node_ids:
        if not node.startswith(prefix):
            continue

        name = node[len(prefix):].split("[", 1)[0]

        test_id = module + "." + name.replace("::", ".")

        if len(test_id) <= 240 and _TEST_ID.fullmatch(test_id):
            result.add(test_id)

    return frozenset(result)
