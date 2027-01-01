import pytest

from development_manager.execution.sandbox_policy import SandboxPolicy
from development_manager.execution.podman_sandbox_command import (
    PodmanSandboxCommand,
)


def test_unique_names():
    builder = PodmanSandboxCommand()

    first = builder.new_name()
    second = builder.new_name()

    assert first != second
    builder.validate_name(first)
    builder.validate_name(second)


@pytest.mark.parametrize("name", [
    "",
    "other-container",
    "--all",
    "../container",
    None,
])
def test_invalid_container_name(name):
    with pytest.raises(ValueError):
        PodmanSandboxCommand().cleanup_command(name)


@pytest.mark.parametrize("image", [
    "",
    "python:latest",
    "sha256:123",
    "--privileged",
    123,
])
def test_invalid_image(image):
    with pytest.raises(ValueError):
        PodmanSandboxCommand(image=image)


@pytest.mark.parametrize("program", [
    "",
    None,
    "x" * 8193,
])
def test_invalid_program(program):
    builder = PodmanSandboxCommand()

    with pytest.raises(ValueError):
        builder.run_command(builder.new_name(), program, 30)


def test_secure_run_command():
    builder = PodmanSandboxCommand(
        SandboxPolicy(1, 512, 32)
    )

    name = builder.new_name()
    command = builder.run_command(name, "print('OK')", 30)

    expected = (
        f"--name={name}",
        "--pull=never",
        "--timeout=30",
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--http-proxy=false",
        "--log-driver=none",
        "--memory=512m",
        "--cpus=1",
        "--pids-limit=32",
        "--user=10001:10001",
        builder.image,
    )

    for argument in expected:
        assert argument in command

    assert "--privileged" not in command
    assert "--volume" not in command
    assert "--mount" not in command
    assert command[-1] == "print('OK')"


def test_cleanup_targets_only_named_container():
    builder = PodmanSandboxCommand()
    name = builder.new_name()
    command = builder.cleanup_command(name)

    assert command[-5:] == (
        "rm", "--force", "--ignore", "--time=0", name
    )


def test_timeout_is_capped():
    builder = PodmanSandboxCommand()

    command = builder.run_command(
        builder.new_name(), "print('OK')", 900
    )

    assert "--timeout=600" in command
