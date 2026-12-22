import pytest
from PIL import Image, ImageDraw

from development_manager.core.tool import ToolRequest
from development_manager.tools import vision as vision_mod
from development_manager.tools.vision import VisionTool, WebcamCaptureTool


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(vision_mod, "SANDBOX_DIR", tmp_path)
    return tmp_path


@pytest.fixture
def sample_images(sandbox):
    img1 = Image.new("RGB", (200, 100), (10, 20, 30))
    ImageDraw.Draw(img1).rectangle([20, 20, 80, 60], fill=(255, 0, 0))
    img1.save(sandbox / "img1.png")

    img2 = Image.new("RGB", (200, 100), (10, 20, 30))
    ImageDraw.Draw(img2).rectangle([20, 20, 80, 60], fill=(255, 0, 0))
    img2.save(sandbox / "img2_same.png")

    Image.new("RGB", (200, 100), (200, 200, 200)).save(sandbox / "img3_diff.png")
    return sandbox


async def test_vision_analyze(sandbox, sample_images):
    result = await VisionTool().run(ToolRequest(
        name="vision",
        arguments={"action": "analyze", "path": "img1.png"},
    ))
    assert result.success is True
    assert result.output["width"] == 200
    assert result.output["height"] == 100
    assert result.output["channels"] == 3
    assert "mean_rgb" in result.output
    assert result.output["edge_pixels"] > 0


async def test_vision_compare_identical(sandbox, sample_images):
    result = await VisionTool().run(ToolRequest(
        name="vision",
        arguments={"action": "compare", "path1": "img1.png", "path2": "img2_same.png"},
    ))
    assert result.success is True
    assert result.output["identical"] is True
    assert result.output["similarity"] > 0.99


async def test_vision_compare_different(sandbox, sample_images):
    result = await VisionTool().run(ToolRequest(
        name="vision",
        arguments={"action": "compare", "path1": "img1.png", "path2": "img3_diff.png"},
    ))
    assert result.success is True
    assert result.output["identical"] is False
    assert result.output["similarity"] < 0.95


async def test_vision_path_traversal_blocked(sandbox):
    result = await VisionTool().run(ToolRequest(
        name="vision",
        arguments={"action": "analyze", "path": "../../../etc/passwd"},
    ))
    assert result.success is False


async def test_vision_missing_file(sandbox):
    result = await VisionTool().run(ToolRequest(
        name="vision",
        arguments={"action": "analyze", "path": "nope.png"},
    ))
    assert result.success is False
    assert "not found" in result.error.lower()


async def test_vision_unknown_action(sandbox):
    result = await VisionTool().run(ToolRequest(
        name="vision",
        arguments={"action": "bogus"},
    ))
    assert result.success is False
    assert "unknown" in result.error.lower()


async def test_webcam_capture_failure_without_camera(sandbox, monkeypatch, approval_auto):
    import cv2

    class FakeCap:
        def __init__(self, device):
            pass

        def isOpened(self):
            return False

        def read(self):
            return False, None

        def release(self):
            pass

    monkeypatch.setattr(cv2, "VideoCapture", lambda device: FakeCap(device))

    result = await WebcamCaptureTool(approval_system=approval_auto).run(ToolRequest(
        name="webcam_capture",
        arguments={},
    ))
    assert result.success is False
    assert "camera" in result.error.lower()
