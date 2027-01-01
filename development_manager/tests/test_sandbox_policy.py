import pytest

from development_manager.execution.sandbox_policy import SandboxPolicy


@pytest.mark.parametrize("key,value", [
    ("cpus", True),
    ("cpus", 0),
    ("cpus", 3),
    ("memory_mb", 255),
    ("memory_mb", 3073),
    ("memory_mb", "512"),
    ("pids", 15),
    ("pids", 129),
    ("pids", None),
])
def test_invalid_limits(key, value):
    with pytest.raises(ValueError):
        SandboxPolicy(**{key: value})


@pytest.mark.parametrize("value", [
    True, 0, 901, float("nan"), float("inf"), "60"
])
def test_invalid_timeout(value):
    with pytest.raises(ValueError):
        SandboxPolicy().timeout(value)


def test_timeout_limit():
    policy = SandboxPolicy()
    assert policy.timeout(0.01) == 0.01
    assert policy.timeout(900) == 600


def test_container_security():
    args = SandboxPolicy(1, 512, 32).container_args()

    for flag in (
        "--rm",
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--user=10001:10001",
        "--cpus=1",
        "--memory=512m",
        "--memory-swap=512m",
        "--pids-limit=32",
    ):
        assert flag in args
