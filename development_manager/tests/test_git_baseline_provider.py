import shutil
import subprocess

import pytest

from development_manager.execution.git_baseline_provider import (
    GitBaselineProvider,
    GitBaselineError,
)


def git(repo, *args, data=b""):
    return subprocess.check_output(
        [
            "git", "-C", str(repo),
            "-c", "user.name=Sandbox Test",
            "-c", "user.email=sandbox@example.com",
            "-c", "commit.gpgsign=false",
            *args,
        ],
        input=data,
        stderr=subprocess.DEVNULL,
        timeout=30,
    )


@pytest.fixture
def repository(tmp_path):
    if not shutil.which("git"):
        pytest.skip("Git unavailable")

    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "core.autocrlf", "false")

    package = tmp_path / "jarvis"
    package.mkdir()

    (package / "example.py").write_bytes(b"x = 1\n")
    (package / "other.py").write_bytes(b"y = 2\n")

    git(tmp_path, "add", "jarvis")
    git(tmp_path, "commit", "-qm", "Baseline")

    revision = git(
        tmp_path, "rev-parse", "HEAD"
    ).decode().strip()

    return tmp_path, revision


def provider(repository, paths=("jarvis/example.py",)):
    repo, revision = repository

    return GitBaselineProvider(repo, revision, paths)


def test_reads_committed_version(repository):
    repo, revision = repository

    (repo / "jarvis/example.py").write_bytes(b"x = 99\n")

    result = provider(repository).read(revision)

    assert result == {"jarvis/example.py": b"x = 1\n"}
    assert (repo / "jarvis/example.py").read_bytes() == b"x = 99\n"


def test_only_approved_files(repository):
    _, revision = repository

    result = provider(repository).read(revision)

    assert "jarvis/other.py" not in result


def test_unapproved_revision(repository):
    with pytest.raises(GitBaselineError):
        provider(repository).read("f" * 40)


def test_missing_file(repository):
    _, revision = repository

    with pytest.raises(GitBaselineError):
        provider(
            repository, ("jarvis/missing.py",)
        ).read(revision)


def test_duplicate_paths(repository):
    with pytest.raises(GitBaselineError):
        provider(
            repository,
            ("jarvis/example.py", "jarvis/example.py"),
        )


def test_file_limit(repository):
    _, revision = repository
    reader = provider(repository)
    reader.MAX_FILE_BYTES = 2

    with pytest.raises(GitBaselineError):
        reader.read(revision)


def test_rejects_symlink_blob(repository):
    repo, _ = repository

    oid = git(
        repo, "hash-object", "-w", "--stdin",
        data=b"example.py",
    ).decode().strip()

    git(
        repo, "update-index", "--add", "--cacheinfo",
        f"120000,{oid},jarvis/link.py",
    )

    git(repo, "commit", "-qm", "Symlink test")

    revision = git(
        repo, "rev-parse", "HEAD"
    ).decode().strip()

    reader = GitBaselineProvider(
        repo, revision, ("jarvis/link.py",)
    )

    with pytest.raises(GitBaselineError):
        reader.read(revision)


def test_detects_corrupt_blob(repository, monkeypatch):
    _, revision = repository
    reader = provider(repository)

    original = reader._git

    def corrupt(*args, **kwargs):
        result = original(*args, **kwargs)

        if args[0] == "cat-file":
            return result.replace(b"x = 1\n", b"x = 9\n")

        return result

    monkeypatch.setattr(reader, "_git", corrupt)

    with pytest.raises(GitBaselineError):
        reader.read(revision)


@pytest.mark.parametrize("revision", [
    "HEAD",
    "main",
    "--invalid",
])
def test_invalid_revision(repository, revision):
    repo, _ = repository

    with pytest.raises(GitBaselineError):
        GitBaselineProvider(
            repo, revision, ("jarvis/example.py",)
        )
