from __future__ import annotations

import ast
import io
import tokenize
import warnings

from dataclasses import dataclass

from development_manager.execution.code_change_proposal import (
    CodeChangeProposal,
    MAX_FILE_BYTES,
)

from development_manager.execution.patch_builder import (
    PatchBuilder,
    PatchBuilderError,
    PatchSet,
)

from development_manager.intelligence.python_source_analysis import (
    PythonSourceAnalyzer,
)


MAX_AST_NODES = 50_000
MAX_AST_DEPTH = 100


@dataclass(frozen=True, slots=True)
class ValidationIssue:
    code: str
    message: str
    path: str | None = None
    line: int | None = None
    column: int | None = None


@dataclass(frozen=True, slots=True)
class ChangeValidationReport:
    proposal_digest: str | None
    patch_digest: str | None
    issues: tuple[ValidationIssue, ...]

    @property
    def valid(self) -> bool:
        return (
            not self.issues
            and self.proposal_digest is not None
            and self.patch_digest is not None
        )


class CodeChangeValidator:
    def __init__(self) -> None:
        self._builder = PatchBuilder()
        self._analyzer = PythonSourceAnalyzer(
            max_source_chars=MAX_FILE_BYTES,
            max_ast_nodes=MAX_AST_NODES,
        )

    @staticmethod
    def _check_depth(tree: ast.AST) -> None:
        stack = [(tree, 1)]

        while stack:
            node, depth = stack.pop()

            if depth > MAX_AST_DEPTH:
                raise ValueError("AST depth exceeded")

            for child in ast.iter_child_nodes(node):
                stack.append((child, depth + 1))

    def _validate_source(
        self,
        path: str,
        content: str,
    ) -> ValidationIssue | None:
        try:
            raw = content.encode("utf-8")
            normalized = raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n")

            encoding, _ = tokenize.detect_encoding(
                io.BytesIO(normalized).readline
            )

            if encoding not in ("utf-8", "utf-8-sig"):
                raise UnicodeError("Unsupported encoding")

            source = normalized.decode(encoding)

        except (UnicodeError, SyntaxError, LookupError):
            return ValidationIssue(
                "CV001", "Invalid UTF-8 encoding", path
            )

        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")

                tree = self._analyzer.parse_tree(
                    source, filename=path
                )

                self._check_depth(tree)

                compile(
                    tree, path, "exec", dont_inherit=True
                )

        except SyntaxError as exc:
            return ValidationIssue(
                "CV002", "Invalid Python syntax",
                path, exc.lineno, exc.offset
            )

        except (ValueError, RecursionError, MemoryError):
            return ValidationIssue(
                "CV003", "Source complexity limit exceeded", path
            )

        return None

    def validate(
        self,
        proposal: CodeChangeProposal,
        originals: dict[str, bytes | None],
        patch: PatchSet,
    ) -> ChangeValidationReport:

        if not isinstance(proposal, CodeChangeProposal):
            return ChangeValidationReport(
                None,
                None,
                (ValidationIssue(
                    "CV004", "Invalid proposal"
                ),),
            )

        try:
            expected_patch = self._builder.build(
                proposal, originals
            )

        except PatchBuilderError:
            return ChangeValidationReport(
                proposal.digest,
                None,
                (ValidationIssue(
                    "CV005", "Source snapshot validation failed"
                ),),
            )

        if type(patch) is not PatchSet or patch != expected_patch:
            return ChangeValidationReport(
                proposal.digest,
                None,
                (ValidationIssue(
                    "CV006", "Patch integrity mismatch"
                ),),
            )

        issues = []

        for change in proposal.changes:
            issue = self._validate_source(
                change.path,
                change.content,
            )

            if issue is not None:
                issues.append(issue)

        return ChangeValidationReport(
            proposal_digest=proposal.digest,
            patch_digest=expected_patch.digest,
            issues=tuple(issues),
        )
