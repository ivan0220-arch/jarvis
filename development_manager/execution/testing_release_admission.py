from dataclasses import dataclass, asdict

from development_manager.execution.runtime_release_builder import digest_of
from development_manager.execution.release_validator import ValidatedRelease
from development_manager.execution.testing_source_snapshot import (
    TestSourceSnapshot,
)
from development_manager.execution.testing_release_quality import (
    ReleaseQualityGate,
)


class ReleaseAdmissionError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class ReleaseAdmissionPlan:
    manifest_sha256: str
    source_digest: str
    quality_digest: str

    @property
    def digest(self):
        return digest_of({
            "version": 1,
            "admission": asdict(self),
        })


class ReleaseQualityAdmission:

    def __init__(self, *, snapshot, **gate_inputs):
        if type(snapshot) is not TestSourceSnapshot:
            raise TypeError("Invalid source snapshot")

        self._snapshot = snapshot
        self._inputs = dict(gate_inputs, snapshot=snapshot)

    def prepare(self, release):
        if type(release) is not ValidatedRelease:
            raise ReleaseAdmissionError("Invalid release")

        baseline = release.as_baseline()
        files = dict(self._snapshot.files)

        if not baseline or any(
            files.get(path) != content
            for path, content in baseline.items()
        ):
            raise ReleaseAdmissionError("Release content mismatch")

        registry = self._inputs["registry"]

        permitted_extra = {
            item.path for item in registry.records
        }
        permitted_extra.add("pyproject.toml")

        if set(files) - set(baseline) - permitted_extra:
            raise ReleaseAdmissionError(
                "Unexpected source outside release"
            )

        report = ReleaseQualityGate.evaluate(**self._inputs)

        if not report.successful:
            raise ReleaseAdmissionError("Quality gate blocked release")

        if report.testing.source_digest != self._snapshot.digest:
            raise ReleaseAdmissionError("Quality source mismatch")

        return ReleaseAdmissionPlan(
            manifest_sha256=release.manifest_sha256,
            source_digest=self._snapshot.digest,
            quality_digest=report.digest,
        )

    def verify(self, release, expected_digest):
        plan = self.prepare(release)

        if plan.digest != expected_digest:
            raise ReleaseAdmissionError(
                "Release admission identity mismatch"
            )

        return plan
