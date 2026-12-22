from unittest.mock import AsyncMock, Mock

import pytest

from development_manager.core.tool import ToolRequest
from development_manager.security.approval_system import (
    ApprovalDecision,
    ApprovalSystem,
)
from development_manager.version_control.git_service import GitService
from development_manager.version_control.git_tool import GitTool


OPERATIONS = [
    ("create_branch", {"branch_name": "feature/test"}),
    ("checkout_branch", {"branch_name": "feature/test"}),
    (
        "create_worktree",
        {
            "branch_name": "agent/test",
            "worktree_path": ".worktrees/test",
        },
    ),
]


@pytest.fixture
def tool():
    instance = object.__new__(GitTool)
    instance.git = Mock(spec=GitService)
    instance.approval_system = None
    return instance


@pytest.fixture
def approval():
    system = Mock(spec=ApprovalSystem)
    system.request = AsyncMock(
        return_value=ApprovalDecision.GRANTED
    )
    return system


async def run_operation(tool, operation, arguments):
    return await tool.run(
        ToolRequest(
            name="git",
            arguments={
                "operation": operation,
                **arguments,
            },
        )
    )


@pytest.mark.parametrize("operation,arguments", OPERATIONS)
async def test_git_mutation_requires_approval(
    tool, operation, arguments
):
    result = await run_operation(
        tool, operation, arguments
    )

    assert result.success is False
    getattr(tool.git, operation).assert_not_called()


@pytest.mark.parametrize("operation,arguments", OPERATIONS)
async def test_git_mutation_rejected(
    tool, approval, operation, arguments
):
    tool.approval_system = approval
    approval.request.return_value = ApprovalDecision.REJECTED

    result = await run_operation(
        tool, operation, arguments
    )

    assert result.success is False
    approval.request.assert_awaited_once()
    getattr(tool.git, operation).assert_not_called()


@pytest.mark.parametrize("operation,arguments", OPERATIONS)
async def test_git_mutation_approved(
    tool, approval, operation, arguments
):
    tool.approval_system = approval
    getattr(tool.git, operation).return_value = "success"

    result = await run_operation(
        tool, operation, arguments
    )

    assert result.success is True
    approval.request.assert_awaited_once()
    getattr(tool.git, operation).assert_called_once()


@pytest.mark.parametrize(
    "operation",
    ["status", "branch", "branches", "diff", "list_worktrees"],
)
async def test_read_only_git_without_approval(tool, operation):
    result = await run_operation(tool, operation, {})

    assert result.success is True


async def test_push_binds_approved_branch(tool, approval):
    tool.approval_system = approval
    tool.git.current_branch.return_value = "feature/approved"

    async def approve(*args, **kwargs):
        tool.git.current_branch.return_value = "feature/other"
        return ApprovalDecision.GRANTED

    approval.request.side_effect = approve

    await run_operation(tool, "push", {})

    tool.git.push.assert_called_once_with(
        remote="origin",
        branch_name="feature/approved",
    )
