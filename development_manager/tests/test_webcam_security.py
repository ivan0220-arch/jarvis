from unittest.mock import AsyncMock, Mock

import numpy as np
import pytest
from PIL import Image

from development_manager.core.tool import ToolRequest
from development_manager.security.approval_system import (
    ApprovalDecision,
    ApprovalSystem,
)
from development_manager.tools import vision as vision_mod
from development_manager.tools.vision import WebcamCaptureTool


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(vision_mod, "SANDBOX_DIR", tmp_path)
    return tmp_path


@pytest.fixture
def camera(monkeypatch):
    capture = Mock()
    capture.isOpened.return_value = True
    capture.read.return_value = (
        True,
        np.zeros((100, 100, 3), dtype=np.uint8),
    )

    factory = Mock(return_value=capture)

    monkeypatch.setattr(
        vision_mod.cv2,
        "VideoCapture",
        factory,
    )

    return factory, capture


@pytest.fixture
def approval():
    system = Mock(spec=ApprovalSystem)
    system.request = AsyncMock(
        return_value=ApprovalDecision.GRANTED
    )
    return system


async def run_capture(tool, **arguments):
    return await tool.run(
        ToolRequest(
            name="webcam_capture",
            arguments=arguments,
        )
    )


async def test_camera_requires_approval(sandbox, camera):
    result = await run_capture(WebcamCaptureTool())

    assert result.success is False
    camera[0].assert_not_called()


async def test_camera_rejected(sandbox, camera, approval):
    approval.request.return_value = ApprovalDecision.REJECTED

    result = await run_capture(
        WebcamCaptureTool(approval_system=approval)
    )

    assert result.success is False
    approval.request.assert_awaited_once()
    camera[0].assert_not_called()


@pytest.mark.parametrize("device", [-1, True, "0", 1.5, None])
async def test_invalid_camera_device(
    sandbox, camera, approval, device
):
    result = await run_capture(
        WebcamCaptureTool(approval_system=approval),
        device=device,
    )

    assert result.success is False
    approval.request.assert_not_awaited()
    camera[0].assert_not_called()


@pytest.mark.parametrize(
    "filename",
    [
        "../outside.jpg",
        "subdir/image.jpg",
        ".env.png",
        "capture.exe",
        "image:stream.jpg",
        "",
        123,
    ],
)
async def test_invalid_camera_filename(
    sandbox, camera, approval, filename
):
    result = await run_capture(
        WebcamCaptureTool(approval_system=approval),
        filename=filename,
    )

    assert result.success is False
    approval.request.assert_not_awaited()
    camera[0].assert_not_called()


async def test_camera_does_not_overwrite(
    sandbox, camera, approval
):
    existing = sandbox / "existing.jpg"
    existing.write_bytes(b"original")

    result = await run_capture(
        WebcamCaptureTool(approval_system=approval),
        filename="existing.jpg",
    )

    assert result.success is False
    assert existing.read_bytes() == b"original"
    camera[0].assert_not_called()


async def test_camera_approved_capture(
    sandbox, camera, approval
):
    result = await run_capture(
        WebcamCaptureTool(approval_system=approval),
        filename="capture.png",
    )

    assert result.success is True
    approval.request.assert_awaited_once()

    with Image.open(sandbox / "capture.png") as image:
        assert image.size == (100, 100)

    camera[1].release.assert_called_once()


async def test_camera_unavailable(
    sandbox, camera, approval
):
    camera[1].isOpened.return_value = False

    result = await run_capture(
        WebcamCaptureTool(approval_system=approval)
    )

    assert result.success is False
    camera[1].release.assert_called_once()


async def test_camera_frame_pixel_limit(
    sandbox, camera, approval, monkeypatch
):
    monkeypatch.setattr(
        vision_mod,
        "MAX_IMAGE_PIXELS",
        100,
    )

    result = await run_capture(
        WebcamCaptureTool(approval_system=approval)
    )

    assert result.success is False
    assert not list(sandbox.iterdir())
    camera[1].release.assert_called_once()


async def test_camera_file_created_during_approval(
    sandbox, camera, approval
):
    async def approve(*args, **kwargs):
        (sandbox / "capture.png").write_bytes(b"original")
        return ApprovalDecision.GRANTED

    approval.request.side_effect = approve

    result = await run_capture(
        WebcamCaptureTool(approval_system=approval),
        filename="capture.png",
    )

    assert result.success is False
    assert (sandbox / "capture.png").read_bytes() == b"original"
