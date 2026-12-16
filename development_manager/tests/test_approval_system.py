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