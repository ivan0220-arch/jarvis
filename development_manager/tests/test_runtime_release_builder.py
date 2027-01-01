from dataclasses import replace
import hashlib

import pytest

from development_manager.execution.release_activation import (
    ActivationSnapshot,
    ResolvedActiveRelease,
)
from development_manager.execution.release_validator import (
    ReleaseFile,
    ValidatedRelease,
)
from development_manager.execution.runtime_release_builder import (
    RuntimeReleaseBuilder,
    RuntimeImageError,
)


RELEASE = "a" * 64
TARGET = "jarvis/example.py"


def baseline():
    return {
        "jarvis/gateway/api/server.py": b"app = None\n",
        "development_manager/core/application.py": b"value = 1\n",
        "jarvis/gateway/api/index.html": b"<html></html>",
        TARGET: b"value = 1\n",
    }


def resolved(path=TARGET, content=b"value = 2\n"):
    return ResolvedActiveRelease(
        snapshot=ActivationSnapshot(RELEASE, None, 1),
        release=ValidatedRelease(
            transaction_id="b" * 32,
            revision="c" * 40,
            manifest_sha256=RELEASE,
            preflight_digest="d" * 64,
            files=(
                ReleaseFile(
                    path,
                    hashlib.sha256(content).hexdigest(),
                    content,
                ),
            ),
        ),
    )


def test_build_runtime():
    base = baseline()

    image = RuntimeReleaseBuilder().build(base, resolved())

    assert dict(image.files)[TARGET] == b"value = 2\n"
    assert base[TARGET] == b"value = 1\n"
    assert image.release_id == RELEASE
    assert image.generation == 1


def test_deterministic_digest():
    builder = RuntimeReleaseBuilder()

    first = builder.build(baseline(), resolved())
    second = builder.build(baseline(), resolved())

    assert first.digest == second.digest


def test_baseline_change_detected():
    builder = RuntimeReleaseBuilder()
    base = baseline()

    first = builder.build(base, resolved())

    base[TARGET] = b"value = 99\n"

    second = builder.build(base, resolved())

    assert first.digest != second.digest


def test_materialize(tmp_path):
    builder = RuntimeReleaseBuilder()
    image = builder.build(baseline(), resolved())

    root = builder.materialize(
        image, image.digest, tmp_path / "runtime"
    )

    assert (root / TARGET).read_bytes() == b"value = 2\n"
    assert (root / "jarvis/gateway/api/index.html").is_file()
    assert not (root / ".env").exists()


def test_existing_directory(tmp_path):
    builder = RuntimeReleaseBuilder()
    image = builder.build(baseline(), resolved())

    with pytest.raises(FileExistsError):
        builder.materialize(image, image.digest, tmp_path)


def test_wrong_digest(tmp_path):
    builder = RuntimeReleaseBuilder()
    image = builder.build(baseline(), resolved())

    target = tmp_path / "runtime"

    with pytest.raises(RuntimeImageError):
        builder.materialize(image, "0" * 64, target)

    assert not target.exists()


@pytest.mark.parametrize("path", [
    "../outside.py",
    "jarvis/.env",
    "jarvis/example.sqlite3",
])
def test_forbidden_baseline(path):
    base = baseline()
    base[path] = b"data"

    with pytest.raises(RuntimeImageError):
        RuntimeReleaseBuilder().build(base, resolved())


def test_case_collision():
    with pytest.raises(RuntimeImageError):
        RuntimeReleaseBuilder().build(
            baseline(), resolved("jarvis/Example.py")
        )


def test_missing_entrypoint():
    base = baseline()
    del base["jarvis/gateway/api/server.py"]

    with pytest.raises(RuntimeImageError):
        RuntimeReleaseBuilder().build(base, resolved())


def test_wrong_release_identity():
    release = resolved()

    release = replace(
        release,
        snapshot=ActivationSnapshot("f" * 64, None, 1),
    )

    with pytest.raises(RuntimeImageError):
        RuntimeReleaseBuilder().build(baseline(), release)


def test_changed_release_content():
    release = resolved()
    item = replace(release.release.files[0], content=b"changed")

    release = replace(
        release,
        release=replace(release.release, files=(item,)),
    )

    with pytest.raises(RuntimeImageError):
        RuntimeReleaseBuilder().build(baseline(), release)


def test_trusted_storage_initializer():
    base = baseline()
    path = "development_manager/storage/__init__.py"

    base[path] = b""

    image = RuntimeReleaseBuilder().build(base, resolved())

    assert dict(image.files)[path] == b""


def test_storage_initializer_change_blocked():
    with pytest.raises(RuntimeImageError):
        RuntimeReleaseBuilder().build(
            baseline(),
            resolved("development_manager/storage/__init__.py"),
        )


def test_storage_database_blocked():
    base = baseline()

    base["development_manager/storage/data/test.sqlite3"] = b"data"

    with pytest.raises(RuntimeImageError):
        RuntimeReleaseBuilder().build(base, resolved())
