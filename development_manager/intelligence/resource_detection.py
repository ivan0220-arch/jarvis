from __future__ import annotations
import csv
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
import psutil
MIB = 1024 * 1024
class ResourceDetectionError(RuntimeError):
    pass
@dataclass(frozen=True, slots=True)
class GPUResource:
    index: int
    name: str
    total_vram_mb: int
    free_vram_mb: int
@dataclass(frozen=True, slots=True)
class ResourceSnapshot:
    logical_cpus: int | None
    ram_total_mb: int
    ram_available_mb: int
    gpus: tuple[GPUResource, ...] | None
    @property
    def gpu_detected(self) -> bool:
        return bool(self.gpus)
    @property
    def gpu_detection_available(self) -> bool:
        return self.gpus is not None
    @property
    def max_free_vram_mb(self) -> int:
        return max(
            (gpu.free_vram_mb for gpu in self.gpus or ()),
            default=0,
        )
def _find_nvidia_smi() -> Path | None:
    if os.name == "nt":
        candidates = [
            Path(os.environ.get(
                "SystemRoot", r"C:\Windows"
            )) / "System32/nvidia-smi.exe",
            Path(os.environ.get(
                "ProgramFiles", r"C:\Program Files"
            )) / "NVIDIA Corporation/NVSMI/nvidia-smi.exe",
        ]
    else:
        candidates = [
            Path("/usr/bin/nvidia-smi"),
            Path("/usr/local/cuda/bin/nvidia-smi"),
        ]
    return next(
        (path for path in candidates if path.is_file()),
        None,
    )
def parse_nvidia_smi(output: str) -> tuple[GPUResource, ...]:
    devices = []
    indexes = set()
    for row in csv.reader(output.splitlines()):
        if not row:
            continue
        if len(row) != 4:
            raise ResourceDetectionError("Invalid GPU response")
        index, name, total, free = (item.strip() for item in row)
        try:
            index = int(index)
            total = int(total)
            free = int(free)
        except ValueError:
            raise ResourceDetectionError("Invalid GPU metrics") from None
        if (
            index < 0
            or index in indexes
            or not name
            or total <= 0
            or not 0 <= free <= total
        ):
            raise ResourceDetectionError("Invalid GPU metrics")
        indexes.add(index)
        devices.append(GPUResource(index, name, total, free))
    return tuple(sorted(devices, key=lambda gpu: gpu.index))
def detect_nvidia_gpus() -> tuple[GPUResource, ...] | None:
    executable = _find_nvidia_smi()
    if executable is None:
        return None
    try:
        result = subprocess.run(
            [
                str(executable),
                "--query-gpu=index,name,memory.total,memory.free",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            shell=False,
            check=True,
        )
        return parse_nvidia_smi(result.stdout)
    except (
        OSError,
        subprocess.SubprocessError,
        ResourceDetectionError,
    ):
        return None
class ResourceDetector:
    def detect(self) -> ResourceSnapshot:
        memory = psutil.virtual_memory()
        cpus = psutil.cpu_count(logical=True)
        return ResourceSnapshot(
            logical_cpus=cpus,
            ram_total_mb=memory.total // MIB,
            ram_available_mb=memory.available // MIB,
            gpus=detect_nvidia_gpus(),
        )
