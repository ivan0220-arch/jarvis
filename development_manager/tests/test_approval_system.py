import asyncio
import os

from development_manager.security.approval_system import (
    ApprovalDecision,
    ApprovalSystem,
)


async def test_auto_approve() -> None:
    os.environ["DM_AUTO_APPROVE"] = "1"

    system = ApprovalSystem(default_timeout=5.0)
    assert system.auto_approve is True

    decision = await system.request(
        reason="test auto",
        step_id="STEP-001",
    )

    assert decision == ApprovalDecision.GRANTED

    print("Auto-approve: PASS")

    os.environ.pop("DM_AUTO_APPROVE", None)


async def test_manual_grant() -> None:
    os.environ.pop("DM_AUTO_APPROVE", None)

    system = ApprovalSystem(default_timeout=5.0)
    assert system.auto_approve is False

    async def grant_later() -> None:
        await asyncio.sleep(0.1)
        pending = system.list_pending()
        assert len(pending) == 1
        system.grant(pending[0].request_id)

    task = asyncio.create_task(grant_later())

    decision = await system.request(
        reason="test manual",
        step_id="STEP-002",
    )

    await task

    assert decision == ApprovalDecision.GRANTED
    assert len(system.list_pending()) == 0

    print("Manual grant: PASS")


async def test_timeout_rejects() -> None:
    os.environ.pop("DM_AUTO_APPROVE", None)

    system = ApprovalSystem(default_timeout=5.0)

    decision = await system.request(
        reason="test timeout",
        step_id="STEP-003",
        timeout=0.1,
    )

    assert decision == ApprovalDecision.REJECTED

    print("Timeout rejects: PASS")


async def main() -> None:
    await test_auto_approve()
    await test_manual_grant()
    await test_timeout_rejects()
    print("ApprovalSystem: ALL TESTS PASSED")


if __name__ == "__main__":
    asyncio.run(main())


import pytest


@pytest.mark.parametrize("timeout", [
    float("nan"),
    float("inf"),
    True,
])
def test_approval_rejects_invalid_default_timeout(timeout):
    with pytest.raises(ValueError):
        ApprovalSystem(default_timeout=timeout)


@pytest.mark.parametrize("timeout", [
    0,
    -1,
    float("nan"),
    float("inf"),
    True,
])
async def test_approval_rejects_invalid_request_timeout(
    timeout, monkeypatch,
):
    monkeypatch.setenv("DM_AUTO_APPROVE", "1")

    system = ApprovalSystem(default_timeout=5.0)

    with pytest.raises(ValueError):
        await system.request("Invalid timeout", timeout=timeout)

    assert system.list_pending() == []
    assert system._requests == {}


async def test_cancelled_approval_cannot_be_granted(monkeypatch):
    monkeypatch.setenv("DM_AUTO_APPROVE", "0")

    system = ApprovalSystem(default_timeout=5.0)

    waiting = asyncio.create_task(system.request("Cancelled operation"))

    await asyncio.sleep(0)

    request_id = system.list_pending()[0].request_id

    waiting.cancel()

    with pytest.raises(asyncio.CancelledError):
        await waiting

    assert system.get(request_id).decision == ApprovalDecision.REJECTED
    assert system.list_pending() == []

    system.grant(request_id)

    assert system.get(request_id).decision == ApprovalDecision.REJECTED
    assert request_id not in system._events


async def test_expired_approval_cannot_be_granted(monkeypatch):
    from development_manager.security import approval_system

    monkeypatch.setenv("DM_AUTO_APPROVE", "0")

    clock = [100.0]

    monkeypatch.setattr(
        approval_system,
        "_monotonic",
        lambda: clock[0],
        raising=False,
    )

    system = ApprovalSystem(default_timeout=5.0)

    waiting = asyncio.create_task(system.request("Expiring operation"))

    await asyncio.sleep(0)

    request_id = system.list_pending()[0].request_id

    clock[0] += 10.0

    system.grant(request_id)

    decision = await waiting

    assert decision == ApprovalDecision.REJECTED
    assert system.get(request_id).decision == ApprovalDecision.REJECTED


@pytest.mark.parametrize("mode", ["auto", "manual", "timeout"])
async def test_resolved_approval_releases_event(mode, monkeypatch):
    monkeypatch.setenv(
        "DM_AUTO_APPROVE",
        "1" if mode == "auto" else "0",
    )

    system = ApprovalSystem(default_timeout=5.0)

    if mode == "manual":
        waiting = asyncio.create_task(system.request("Manual cleanup"))

        await asyncio.sleep(0)

        request_id = system.list_pending()[0].request_id
        system.grant(request_id)

        await waiting
    else:
        await system.request(
            "Event cleanup",
            timeout=0.01,
        )

    assert system.list_pending() == []
    assert system._events == {}
