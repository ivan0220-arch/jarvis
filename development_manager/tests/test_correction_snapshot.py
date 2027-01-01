import pytest

from dataclasses import replace

from development_manager.execution.testing_source_snapshot import (
    TestSourceSnapshot as Snapshot,
)
from development_manager.knowledge.correction_snapshot import (
    CorrectionSnapshotArtifact as Artifact,
)
from development_manager.knowledge.correction_proposal import CorrectionError
from development_manager.tests.test_correction_proposal import proposal

PATH = "jarvis/example.py"


def snapshot(content):
    return Snapshot({PATH: content})


def test_stable_manifest():
    assert Artifact.encode(snapshot(b"value = 1")) == Artifact.encode(
        snapshot(b"value = 1")
    )


def test_changed_source():
    assert Artifact.digest(snapshot(b"value = 1")) != Artifact.digest(
        snapshot(b"value = 42")
    )


@pytest.fixture
def env():
    baseline = snapshot(b"value = 1")
    candidate = snapshot(b"value = 42")

    item = replace(
        proposal(),
        baseline_digest=Artifact.digest(baseline),
        candidate_digest=Artifact.digest(candidate),
    )

    return item, baseline, candidate


def test_valid_pair(env):
    assert Artifact.validate_pair(*env)


@pytest.mark.parametrize("position", [1, 2])
def test_changed_snapshot(env, position):
    values = list(env)
    values[position] = snapshot(b"value = 99")

    with pytest.raises(CorrectionError):
        Artifact.validate_pair(*values)


def test_invalid_snapshot():
    with pytest.raises(TypeError):
        Artifact.encode({})
