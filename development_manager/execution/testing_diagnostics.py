from dataclasses import dataclass
from enum import StrEnum

from development_manager.execution.testing_profiles import TestPlatform


class DiagnosticKind(StrEnum):
    FUNCTIONAL_FAILURE = "functional_failure"
    INFRASTRUCTURE_ERROR = "infrastructure_error"
    TIMEOUT = "timeout"
    BLOCKED = "blocked"
    PENDING_EXECUTION = "pending_execution"


class DiagnosticAction(StrEnum):
    INVESTIGATE_CODE = "investigate_code"
    CHECK_INFRASTRUCTURE = "check_infrastructure"
    VERIFY_RECOVERY = "verify_recovery"
    OWNER_REVIEW = "owner_review"


@dataclass(frozen=True, slots=True)
class TestDiagnostic:
    path: str
    platform: TestPlatform
    attempt_id: str
    kind: DiagnosticKind
    action: DiagnosticAction
    candidate_test_ids: tuple[str, ...] = ()
    confirmed_failure_ids: tuple[str, ...] = ()
    confirmed_error_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class DiagnosticReport:
    execution_digest: str
    source_digest: str
    diagnostics: tuple[TestDiagnostic, ...]

    @property
    def code_investigations(self):
        return tuple(
            item for item in self.diagnostics
            if item.action is DiagnosticAction.INVESTIGATE_CODE
        )

    @property
    def repair_candidates(self):
        return tuple(
            item for item in self.code_investigations
            if item.confirmed_failure_ids
        )

    @property
    def infrastructure_investigations(self):
        return tuple(
            item for item in self.diagnostics
            if item.action is not DiagnosticAction.INVESTIGATE_CODE
        )


class DiagnosticsManager:

    @staticmethod
    def evaluate(store, snapshot):
        from development_manager.execution.testing_schedule_store import (
            TestScheduleStore,
            ScheduleState as State,
        )
        from development_manager.execution.testing_source_snapshot import (
            TestSourceSnapshot,
        )

        if type(store) is not TestScheduleStore:
            raise TypeError("Invalid schedule store")

        if type(snapshot) is not TestSourceSnapshot:
            raise TypeError("Invalid source snapshot")

        if not store.execution_approved(snapshot):
            raise PermissionError("Diagnosis requires approved execution")

        rules = {
            State.FAILED: (
                DiagnosticKind.FUNCTIONAL_FAILURE,
                DiagnosticAction.INVESTIGATE_CODE,
            ),
            State.ERROR: (
                DiagnosticKind.INFRASTRUCTURE_ERROR,
                DiagnosticAction.CHECK_INFRASTRUCTURE,
            ),
            State.TIMEOUT: (
                DiagnosticKind.TIMEOUT,
                DiagnosticAction.CHECK_INFRASTRUCTURE,
            ),
            State.BLOCKED: (
                DiagnosticKind.BLOCKED,
                DiagnosticAction.OWNER_REVIEW,
            ),
            State.RUNNING: (
                DiagnosticKind.PENDING_EXECUTION,
                DiagnosticAction.VERIFY_RECOVERY,
            ),
        }

        diagnostics = []

        for record in store.snapshot():
            if record.state not in rules:
                continue

            kind, action = rules[record.state]

            candidates = (
                DiagnosticsManager._candidate_ids(record.task, snapshot)
                if record.state is State.FAILED else ()
            )

            diagnostics.append(TestDiagnostic(
                path=record.task.path,
                platform=record.task.platform,
                attempt_id=record.attempt_id,
                kind=kind,
                action=action,
                candidate_test_ids=candidates,
                confirmed_failure_ids=DiagnosticsManager._confirmed_ids(
                    record, snapshot, "failure"
                ),
                confirmed_error_ids=DiagnosticsManager._confirmed_ids(
                    record, snapshot, "error"
                ),
            ))

        return DiagnosticReport(
            execution_digest=snapshot.bind(store.schedule),
            source_digest=snapshot.digest,
            diagnostics=tuple(diagnostics),
        )

    @staticmethod
    def _candidate_ids(task, snapshot):
        from development_manager.execution.sandbox_diagnostics import (
            trusted_test_ids,
        )

        allowed = trusted_test_ids(
            dict(snapshot.files),
            (task.path,),
        )

        module = task.path.removesuffix(".py").replace("/", ".")
        prefix = task.path + "::"

        result = set()

        for node in task.node_ids:
            if not node.startswith(prefix):
                continue

            name = node[len(prefix):].split("[", 1)[0]
            test_id = module + "." + name.replace("::", ".")

            if test_id in allowed:
                result.add(test_id)

        return tuple(sorted(result))[:32]

    @staticmethod
    def _confirmed_ids(record, snapshot, kind):
        from development_manager.execution.sandbox_diagnostics import (
            selected_test_ids,
            trusted_test_ids,
        )

        allowed = (
            selected_test_ids(
                record.task.path,
                record.task.node_ids,
            )
            & trusted_test_ids(
                dict(snapshot.files),
                (record.task.path,),
            )
        )

        return tuple(sorted({
            item.test_id
            for item in record.diagnostics
            if item.kind == kind and item.test_id in allowed
        }))
