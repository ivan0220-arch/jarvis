import pytest
from PIL import Image

from development_manager.core.tool import ToolRequest
from development_manager.tools import vision as vision_mod
from development_manager.tools.vision import VisionTool


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(vision_mod, "SANDBOX_DIR", tmp_path)

    Image.new("RGB", (200, 100)).save(tmp_path / "valid.png")

    return tmp_path


async def analyze(path):
    return await VisionTool().run(
        ToolRequest(
            name="vision",
            arguments={"action": "analyze", "path": path},
        )
    )


async def compare(path1, path2):
    return await VisionTool().run(
        ToolRequest(
            name="vision",
            arguments={
                "action": "compare",
                "path1": path1,
                "path2": path2,
            },
        )
    )


@pytest.mark.parametrize("path", [123, True, [], {}, "   "])
async def test_invalid_path_type(sandbox, path):
    result = await analyze(path)

    assert result.success is False
    assert result.error


async def test_valid_jpeg(sandbox):
    Image.new("RGB", (100, 100)).save(sandbox / "valid.jpg")

    result = await analyze("valid.jpg")

    assert result.success is True


async def test_external_image_rejected(sandbox):
    outside = sandbox.parent / "outside.png"
    Image.new("RGB", (100, 100)).save(outside)

    result = await analyze(str(outside))

    assert result.success is False


async def test_sensitive_filename_rejected(sandbox):
    Image.new("RGB", (100, 100)).save(sandbox / ".env.png")

    result = await analyze(".env.png")

    assert result.success is False


async def test_wrong_extension_rejected(sandbox):
    Image.new("RGB", (100, 100)).save(
        sandbox / "image.txt",
        format="PNG",
    )

    result = await analyze("image.txt")

    assert result.success is False


async def test_disguised_format_rejected(sandbox):
    Image.new("RGB", (100, 100)).save(
        sandbox / "fake.png",
        format="GIF",
    )

    result = await analyze("fake.png")

    assert result.success is False


async def test_corrupted_image_rejected(sandbox):
    (sandbox / "broken.png").write_bytes(b"invalid image")

    result = await analyze("broken.png")

    assert result.success is False


async def test_file_size_limit(sandbox, monkeypatch):
    monkeypatch.setattr(
        vision_mod,
        "MAX_IMAGE_FILE_SIZE",
        10,
        raising=False,
    )

    result = await analyze("valid.png")

    assert result.success is False
    assert "size" in result.error.lower()


async def test_pixel_limit(sandbox, monkeypatch):
    monkeypatch.setattr(
        vision_mod,
        "MAX_IMAGE_PIXELS",
        100,
        raising=False,
    )

    result = await analyze("valid.png")

    assert result.success is False


async def test_compare_invalid_argument(sandbox):
    result = await compare("valid.png", 123)

    assert result.success is False


async def test_compare_second_image_pixel_limit(
    sandbox, monkeypatch
):
    Image.new("RGB", (10, 10)).save(sandbox / "small.png")

    monkeypatch.setattr(
        vision_mod,
        "MAX_IMAGE_PIXELS",
        1000,
        raising=False,
    )

    result = await compare("small.png", "valid.png")

    assert result.success is False
