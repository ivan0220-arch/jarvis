import asyncio
import sys

from pathlib import Path

from development_manager.execution.testing_registry_scan import scan_local_tests
from development_manager.execution.testing_performance_monitor import PerformanceMonitor
from development_manager.execution.testing_performance_environment import environment_digest
from development_manager.execution.testing_profiles import TestPlatform
from development_manager.execution.runtime_release_builder import (
    digest_of, file_hashes,
)


def source_digest():
    root = Path(__file__).resolve().parent

    files = {
        name: (root / name).read_bytes()
        for name in (
            "testing_registry.py",
            "testing_registry_scan.py",
            "sandbox_diagnostics.py",
        )
    }

    return digest_of(file_hashes(files))


async def measure_registry(root, label):
    registry = await asyncio.to_thread(scan_local_tests, root)

    source = source_digest()

    async def operation():
        current = await asyncio.to_thread(scan_local_tests, root)

        if current.digest != registry.digest:
            raise RuntimeError("Test registry changed during benchmark")

    platform = {
        "win32": TestPlatform.WINDOWS,
        "linux": TestPlatform.LINUX,
    }.get(sys.platform)

    if platform is None:
        raise RuntimeError("Unsupported benchmark platform")

    sample = await PerformanceMonitor().measure(
        operation,
        workload_digest=digest_of({
            "version": 1,
            "operation": "registry_scan",
            "registry": registry.digest,
        }),
        source_digest=source,
        environment_digest=environment_digest(label),
        platform=platform,
        repeats=5,
        warmup=1,
    )

    if source_digest() != source:
        raise RuntimeError("Benchmark source changed")

    return sample
