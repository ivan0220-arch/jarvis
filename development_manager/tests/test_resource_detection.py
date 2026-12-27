import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from development_manager.intelligence import resource_detection as rd


def test_resource_snapshot(monkeypatch):
    monkeypatch.setattr(rd.psutil, "cpu_count", lambda **kw: 4)
    monkeypatch.setattr(
        rd.psutil, "virtual_memory",
        lambda: SimpleNamespace(
            total=16384 * rd.MIB,
            available=8192 * rd.MIB,
        ),
    )
    monkeypatch.setattr(rd, "detect_nvidia_gpus", lambda: None)

    result = rd.ResourceDetector().detect()

    assert result.logical_cpus == 4
    assert result.ram_total_mb == 16384
    assert result.ram_available_mb == 8192
    assert not result.gpu_detected
    assert not result.gpu_detection_available


def test_dual_gpu_station():
    gpus = rd.parse_nvidia_smi(
        "0, RTX 2080 Ti, 22528, 21000\n"
        "1, RTX 2080 Ti, 22528, 18000\n"
    )

    result = rd.ResourceSnapshot(16, 131072, 110000, gpus)

    assert len(result.gpus) == 2
    assert result.gpu_detected
    assert result.gpu_detection_available
    assert result.max_free_vram_mb == 21000


def test_empty_gpu_response():
    assert rd.parse_nvidia_smi("") == ()


@pytest.mark.parametrize("output", [
    "invalid",
    "0, GPU, unknown, 8000",
    "0, GPU, 10000, 11000",
    "0, GPU, 10000, -1",
    "-1, GPU, 10000, 8000",
    "0, GPU, 0, 0",
    "0, GPU, 10000, 8000\n0, GPU, 10000, 8000",
])
def test_invalid_gpu_response(output):
    with pytest.raises(rd.ResourceDetectionError):
        rd.parse_nvidia_smi(output)


def test_nvidia_missing(monkeypatch):
    monkeypatch.setattr(rd, "_find_nvidia_smi", lambda: None)

    def forbidden(*args, **kwargs):
        pytest.fail("Unexpected subprocess execution")

    monkeypatch.setattr(rd.subprocess, "run", forbidden)

    assert rd.detect_nvidia_gpus() is None


def test_nvidia_command(monkeypatch):
    monkeypatch.setattr(
        rd, "_find_nvidia_smi", lambda: Path("nvidia-smi")
    )

    def run(command, **kwargs):
        assert kwargs["timeout"] == 5
        assert kwargs["shell"] is False
        return SimpleNamespace(
            stdout="0, RTX 2080 Ti, 22528, 20000"
        )

    monkeypatch.setattr(rd.subprocess, "run", run)

    result = rd.detect_nvidia_gpus()

    assert result[0].total_vram_mb == 22528
    assert result[0].free_vram_mb == 20000


@pytest.mark.parametrize("error", [
    OSError("Unavailable"),
    subprocess.TimeoutExpired("nvidia-smi", 5),
    subprocess.CalledProcessError(1, "nvidia-smi"),
])
def test_nvidia_failure(monkeypatch, error):
    monkeypatch.setattr(
        rd, "_find_nvidia_smi", lambda: Path("nvidia-smi")
    )

    def run(*args, **kwargs):
        raise error

    monkeypatch.setattr(rd.subprocess, "run", run)

    assert rd.detect_nvidia_gpus() is None


def test_invalid_driver_response(monkeypatch):
    monkeypatch.setattr(
        rd, "_find_nvidia_smi", lambda: Path("nvidia-smi")
    )
    monkeypatch.setattr(
        rd.subprocess, "run",
        lambda *args, **kwargs: SimpleNamespace(stdout="invalid"),
    )

    assert rd.detect_nvidia_gpus() is None
