import json

from development_manager.execution.testing_schedule_store import (
    ScheduleState,
)


def classify_windows_result(raw, exit_code, expected_count):
    if (
        type(raw) is not bytes
        or len(raw) > 32768
        or type(exit_code) is not int
        or type(expected_count) is not int
        or not 1 <= expected_count <= 20000
    ):
        return ScheduleState.ERROR

    try:
        report = json.loads(raw)
    except (ValueError, RecursionError):
        return ScheduleState.ERROR

    fields = {
        "version", "collection_matched", "exit_code",
        "passed", "failed", "errors", "skipped",
    }

    if (
        type(report) is not dict
        or set(report) not in (fields, fields | {"diagnostics"})
        or type(report["version"]) is not int
        or report["version"] != 1
        or report["collection_matched"] is not True
        or type(report["exit_code"]) is not int
        or report["exit_code"] != exit_code
    ):
        return ScheduleState.ERROR

    for name in ("passed", "failed", "errors", "skipped"):
        if (
            type(report[name]) is not int
            or not 0 <= report[name] <= expected_count
        ):
            return ScheduleState.ERROR

    if report["errors"] or exit_code not in (0, 1):
        return ScheduleState.ERROR

    if report["skipped"]:
        return ScheduleState.BLOCKED

    if report["passed"] + report["failed"] != expected_count:
        return ScheduleState.ERROR

    if exit_code == 0 and report["failed"] == 0:
        return ScheduleState.PASSED

    if exit_code == 1 and report["failed"] > 0:
        return ScheduleState.FAILED

    return ScheduleState.ERROR

def extract_windows_diagnostics(raw, task, snapshot):
    from development_manager.execution.sandbox_diagnostics import (
        parse_diagnostics,
        selected_test_ids,
        trusted_test_ids,
    )

    if type(raw) is not bytes or len(raw) > 32768:
        raise ValueError("Invalid diagnostics report")

    report = json.loads(raw)

    if (
        type(report) is not dict
        or report.get("collection_matched") is not True
    ):
        return ()

    allowed = (
        selected_test_ids(task.path, task.node_ids)
        & trusted_test_ids(
            dict(snapshot.files),
            (task.path,),
        )
    )

    return parse_diagnostics(
        report.get("diagnostics", []),
        allowed,
    )

def extract_windows_diagnostics(raw, task, snapshot):
    from development_manager.execution.sandbox_diagnostics import (
        parse_diagnostics,
        selected_test_ids,
        trusted_test_ids,
    )

    if type(raw) is not bytes or len(raw) > 32768:
        raise ValueError("Invalid diagnostics report")

    report = json.loads(raw)

    if (
        type(report) is not dict
        or report.get("collection_matched") is not True
    ):
        return ()

    allowed = (
        selected_test_ids(task.path, task.node_ids)
        & trusted_test_ids(
            dict(snapshot.files),
            (task.path,),
        )
    )

    return parse_diagnostics(
        report.get("diagnostics", []),
        allowed,
    )
