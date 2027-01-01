from development_manager.execution.testing_report import (
    TestExecutionReport,
)
from development_manager.execution.testing_release_quality import (
    ReleaseQualityReport,
)


class TestReportRenderer:

    @staticmethod
    def render(report):
        if type(report) is not TestExecutionReport:
            raise TypeError("Invalid execution report")

        lines = [
            "JARVIS TEST EXECUTION REPORT",
            f"Execution: {report.execution_digest}",
            f"Source: {report.source_digest}",
            f"Approved: {report.approved}",
            f"Total files: {report.total_files}",
            f"Total selected cases: {report.total_cases}",
            f"Verified passed cases: {report.passed_cases}",
            "",
            "EXECUTION STATES",
        ]

        lines.extend(
            f"{state}: {count}"
            for state, count in report.counts.items()
        )

        lines.append("")
        lines.append("TEST FILES")

        for item in report.files:
            lines.append(
                f"{item.platform.value} | "
                f"{item.state.value} | {item.path}"
            )

            for diagnostic in item.diagnostics:
                identifier = diagnostic.test_id or "unknown"
                lines.append(
                    f"  {diagnostic.kind}: {identifier}"
                )

        lines.append("")
        lines.append(f"Report SHA256: {report.digest}")

        return "\n".join(lines)

    @staticmethod
    def render_quality(report):
        if type(report) is not ReleaseQualityReport:
            raise TypeError("Invalid quality report")

        lines = [
            "JARVIS RELEASE QUALITY REPORT",
            f"Decision: {report.state.value}",
            f"Testing passed: {report.testing.successful}",
            f"Fault coverage verified: {report.testing.fault_verified}",
        ]

        if report.performance is None:
            lines.append("Performance: not verified")
        else:
            lines.append(
                f"Performance passed: {report.performance.successful}"
            )

        if report.testing.source_digest is not None:
            lines.append(
                f"Source: {report.testing.source_digest}"
            )

        if report.reasons:
            lines.append("BLOCKING REASONS")
            lines.extend(report.reasons)

        lines.append(f"Report SHA256: {report.digest}")

        return "\n".join(lines)
