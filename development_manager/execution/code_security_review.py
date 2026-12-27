from __future__ import annotations

import ast
import warnings

from dataclasses import dataclass
from enum import StrEnum

from development_manager.core.secret_masker import mask_secrets

from development_manager.execution.code_change_proposal import (
    CodeChangeProposal,
)

from development_manager.execution.patch_builder import PatchSet

from development_manager.execution.code_change_validator import (
    CodeChangeValidator,
    ChangeValidationReport,
)


class SecurityReviewState(StrEnum):
    BLOCKED = "blocked"
    REVIEW_REQUIRED = "review_required"
    NO_FINDINGS = "no_findings"


@dataclass(frozen=True, slots=True)
class SecurityFinding:
    code: str
    message: str
    path: str | None = None
    line: int | None = None
    blocking: bool = False


@dataclass(frozen=True, slots=True)
class SecurityReviewReport:
    validation: ChangeValidationReport
    findings: tuple[SecurityFinding, ...]

    @property
    def state(self) -> SecurityReviewState:
        if not self.validation.valid:
            return SecurityReviewState.BLOCKED

        if any(item.blocking for item in self.findings):
            return SecurityReviewState.BLOCKED

        if self.findings:
            return SecurityReviewState.REVIEW_REQUIRED

        return SecurityReviewState.NO_FINDINGS

    @property
    def requires_owner_approval(self) -> bool:
        return True


SENSITIVE_MODULES = frozenset({
    "os", "sys", "subprocess", "pathlib",
    "socket", "socketserver", "requests",
    "httpx", "urllib", "ssl", "ftplib",
    "smtplib", "paramiko", "ctypes",
    "pickle", "marshal", "yaml", "importlib",
    "shutil", "tempfile", "builtins", "runpy",
    "multiprocessing", "winreg", "win32api",
    "base64", "code", "codeop", "inspect",
    "signal", "resource", "sqlite3",
})

SENSITIVE_NAMES = frozenset({
    "eval", "exec", "compile", "__import__",
    "open", "getattr", "setattr", "delattr",
    "globals", "locals", "vars", "breakpoint",
    "__builtins__", "__globals__", "__dict__",
    "__subclasses__", "__getattribute__",
    "__code__", "__closure__",
})

SENSITIVE_ATTRIBUTES = SENSITIVE_NAMES | {
    "system", "popen", "spawn", "spawnv",
    "write_text", "write_bytes", "unlink",
    "rmtree", "remove", "rename", "replace",
    "getenv", "environ", "connect",
    "send", "sendall", "request", "post",
    "exec_module", "import_module",
    "__mro__", "__bases__",
}

SENSITIVE_SETTINGS = frozenset({
    "JARVIS_AUTH_DISABLED",
    "DM_AUTO_APPROVE",
    "JARVIS_PASSWORD",
    "JARVIS_SECRET_KEY",
    "OPENAI_API_KEY",
    "DEEPSEEK_API_KEY",
    "TELEGRAM_BOT_TOKEN",
})

PROTECTED_PATHS = (
    "development_manager/security/",
    "development_manager/core/secret_masker.py",
    "development_manager/execution/code_change_validator.py",
    "development_manager/execution/code_security_review.py",
    "jarvis/gateway/api/auth.py",
    "jarvis/gateway/api/api_keys.py",
    "jarvis/gateway/api/server.py",
)


class CodeSecurityReviewer:
    def __init__(self) -> None:
        self._validator = CodeChangeValidator()

    def review(
        self,
        proposal: CodeChangeProposal,
        originals: dict[str, bytes | None],
        patch: PatchSet,
    ) -> SecurityReviewReport:

        validation = self._validator.validate(
            proposal, originals, patch
        )

        findings = {}

        def add(code, message, path=None, line=None, blocking=False):
            findings.setdefault(
                (code, path),
                SecurityFinding(
                    code, message, path, line, blocking
                ),
            )

        if not validation.valid:
            return SecurityReviewReport(validation, ())

        try:
            if mask_secrets(proposal.summary) != proposal.summary:
                add("SR001", "Possible secret in summary", blocking=True)

            for change in proposal.changes:
                path = change.path
                source = change.content

                if mask_secrets(source) != source:
                    add(
                        "SR001", "Possible secret in source",
                        path, blocking=True
                    )

                if any(
                    path.casefold().startswith(item)
                    for item in PROTECTED_PATHS
                ):
                    add(
                        "SR002", "Security-sensitive component modification",
                        path
                    )

                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    tree = ast.parse(
                        source.removeprefix("\ufeff"),
                        filename=path,
                    )

                self._inspect_tree(tree, path, add)

        except Exception:
            add("SR007", "Security analysis failed", blocking=True)

        return SecurityReviewReport(
            validation,
            tuple(findings.values()),
        )

    @staticmethod
    def _inspect_tree(tree, path, add):
        for node in ast.walk(tree):
            line = getattr(node, "lineno", None)

            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]

            elif isinstance(node, ast.ImportFrom):
                modules = [node.module or ""]
                modules.extend(alias.name for alias in node.names)

            else:
                modules = []

            if any(
                name.split(".")[0] in SENSITIVE_MODULES
                for name in modules
            ):
                add("SR003", "Sensitive module import", path, line)

            if (
                isinstance(node, ast.Name)
                and node.id in SENSITIVE_NAMES
            ) or (
                isinstance(node, ast.Attribute)
                and node.attr in SENSITIVE_ATTRIBUTES
            ):
                add("SR004", "Sensitive operation", path, line)

            if isinstance(node, ast.Constant):
                value = node.value

                if isinstance(value, str):
                    if value in SENSITIVE_SETTINGS:
                        add("SR005", "Sensitive configuration", path, line)

                    if mask_secrets(value) != value:
                        add(
                            "SR001", "Possible secret in string",
                            path, line, True
                        )

            if isinstance(node, ast.keyword):
                value = node.value

                if isinstance(value, ast.Constant):
                    if (
                        node.arg == "verify" and value.value is False
                    ) or (
                        node.arg == "shell" and value.value is True
                    ):
                        add(
                            "SR006", "Risky execution or transport setting",
                            path, line
                        )
