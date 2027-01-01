import os
import pytest

from development_manager.execution.runtime_boot_evidence import (
    BootEvidence,
    reboot_confirmed,
    read_windows_boot_evidence,
)
from development_manager.execution.runtime_restart_store import (
    RuntimeRestartStore,
)


MACHINE = "a" * 64
OLD = BootEvidence(MACHINE, 100000)
NEW = BootEvidence(MACHINE, 1000)


def make_store(tmp_path):
    return RuntimeRestartStore(
        tmp_path / "restart.sqlite3",
        create=True,
    )


def test_confirmed_reboot():
    assert reboot_confirmed(OLD, NEW)


def test_same_boot_blocked():
    assert not reboot_confirmed(
        OLD, BootEvidence(MACHINE, 110000)
    )


def test_small_difference_blocked():
    assert not reboot_confirmed(
        OLD, BootEvidence(MACHINE, 99999)
    )


def test_other_machine_blocked():
    assert not reboot_confirmed(
        OLD, BootEvidence("b" * 64, 1000)
    )


def test_invalid_boot_evidence():
    with pytest.raises(ValueError):
        BootEvidence(MACHINE, -1)


def test_reboot_recovery_persists(tmp_path):
    store = make_store(tmp_path)

    store.reserve(boot_evidence=OLD)

    restored = RuntimeRestartStore(
        tmp_path / "restart.sqlite3"
    )

    assert restored.recover_after_reboot(NEW)
    assert not restored.snapshot().pending
    assert restored.snapshot().consecutive_attempts == 1


def test_same_boot_pending_preserved(tmp_path):
    store = make_store(tmp_path)

    store.reserve(boot_evidence=OLD)

    current = BootEvidence(MACHINE, 200000)

    assert not store.recover_after_reboot(current)
    assert store.snapshot().pending


def test_missing_boot_evidence_blocked(tmp_path):
    store = make_store(tmp_path)

    store.reserve()

    assert not store.recover_after_reboot(NEW)
    assert store.snapshot().pending


def test_reboot_budget_preserved(tmp_path):
    store = make_store(tmp_path)

    for _ in range(3):
        assert store.reserve(boot_evidence=OLD)
        assert store.recover_after_reboot(NEW)

    assert store.snapshot().locked_out
    assert store.reserve() is None


@pytest.mark.skipif(
    os.name != "nt",
    reason="Windows system uptime required",
)
def test_real_windows_boot_evidence():
    first = read_windows_boot_evidence()
    second = read_windows_boot_evidence()

    assert first.machine_id == second.machine_id
    assert second.uptime_ms >= first.uptime_ms


from development_manager.execution import runtime_supervisor

from development_manager.execution.managed_process import (
    PythonProcessBackend,
)
from development_manager.execution.runtime_supervisor import (
    RuntimeSupervisor,
    RuntimeState,
)
from development_manager.execution.runtime_instance_lock import (
    RuntimeInstanceLock,
)


def make_supervisor(tmp_path, store):
    return RuntimeSupervisor(
        PythonProcessBackend(
            ("-c", "pass"),
            tmp_path,
            windows_job=True,
        ),
        restart_store=store,
        instance_lock=RuntimeInstanceLock(
            tmp_path / "runtime.lock"
        ),
        recovery_timeout=1,
    )


@pytest.mark.skipif(os.name != "nt", reason="Windows required")
async def test_supervisor_reboot_recovery(tmp_path, monkeypatch):
    store = make_store(tmp_path)

    store.reserve(boot_evidence=OLD)

    monkeypatch.setattr(
        runtime_supervisor,
        "read_windows_boot_evidence",
        lambda: NEW,
    )

    result = await make_supervisor(tmp_path, store).run()

    assert result.state == RuntimeState.STOPPED
    assert result.starts == 1
    assert not store.snapshot().pending

    print("AUTOMATIC BOOT RECOVERY OK")


@pytest.mark.skipif(os.name != "nt", reason="Windows required")
async def test_supervisor_same_boot_blocked(tmp_path, monkeypatch):
    store = make_store(tmp_path)

    store.reserve(boot_evidence=OLD)

    monkeypatch.setattr(
        runtime_supervisor,
        "read_windows_boot_evidence",
        lambda: BootEvidence(MACHINE, 200000),
    )

    result = await make_supervisor(tmp_path, store).run()

    assert result.state == RuntimeState.ERROR
    assert result.starts == 0
    assert store.snapshot().pending


@pytest.mark.skipif(os.name != "nt", reason="Windows required")
async def test_supervisor_reboot_lockout(tmp_path, monkeypatch):
    store = make_store(tmp_path)

    for _ in range(2):
        store.complete(store.reserve(), 17, 0)

    store.reserve(boot_evidence=OLD)

    monkeypatch.setattr(
        runtime_supervisor,
        "read_windows_boot_evidence",
        lambda: NEW,
    )

    result = await make_supervisor(tmp_path, store).run()

    assert result.state == RuntimeState.LOCKED_OUT
    assert result.starts == 0
    assert store.snapshot().locked_out


@pytest.mark.skipif(os.name != "nt", reason="Windows required")
async def test_boot_evidence_reserved_before_launch(
    tmp_path, monkeypatch
):
    store = make_store(tmp_path)

    captured = []
    original = RuntimeRestartStore.reserve

    def reserve(self, *, boot_evidence=None):
        captured.append(boot_evidence)

        return original(
            self, boot_evidence=boot_evidence
        )

    monkeypatch.setattr(
        RuntimeRestartStore, "reserve", reserve
    )

    monkeypatch.setattr(
        runtime_supervisor,
        "read_windows_boot_evidence",
        lambda: NEW,
    )

    result = await make_supervisor(tmp_path, store).run()

    assert result.state == RuntimeState.STOPPED
    assert captured == [NEW]
