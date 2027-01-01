import os
import sys
from pathlib import Path

from development_manager.execution.linux_worker_queue import LinuxWorkerQueueStore
from development_manager.execution.linux_worker_runtime import LinuxWorkerRuntime
from development_manager.execution.linux_worker_component import LinuxWorkerComponent
from development_manager.execution.runtime_instance_lock import RuntimeInstanceLock
from development_manager.tools.linux_syntax_check import LinuxSyntaxCheckTool
from development_manager.tools.hybrid_syntax_check import HybridSyntaxCheckTool


def read_linux_worker_enabled():
    value = os.getenv("JARVIS_LINUX_WORKER_ENABLED", "0")

    if value not in ("0", "1"):
        raise ValueError("Invalid Linux Worker configuration")

    return value == "1"


def configure_linux_worker(app, tools, root, *, enabled=False):
    if type(enabled) is not bool:
        raise TypeError("Invalid Linux Worker flag")

    if not enabled:
        return None

    if sys.platform != "win32":
        raise RuntimeError("Windows WSL runtime required")

    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)

    database = root / "queue.sqlite3"

    store = LinuxWorkerQueueStore(
        database,
        create=not database.exists(),
    )

    runtime = LinuxWorkerRuntime(
        store,
        RuntimeInstanceLock(root / "worker.lock"),
        poll_interval=0.1,
    )

    worker = LinuxWorkerComponent(runtime)

    tools.register(LinuxSyntaxCheckTool(worker))
    tools.register(HybridSyntaxCheckTool(tools))

    app.registry.register(worker)

    return worker
