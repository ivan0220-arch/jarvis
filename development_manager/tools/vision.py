from __future__ import annotations

from io import BytesIO
from pathlib import Path, PureWindowsPath

import cv2
import numpy as np
from PIL import Image

from development_manager.core.tool import Tool, ToolRequest, ToolResult
from development_manager.security.path_policy import FileAccessPolicy
from development_manager.security.approval_system import (
    ApprovalSystem,
    ApprovalDecision,
)


SANDBOX_DIR = Path("development_manager/storage/vision").resolve()


MAX_IMAGE_FILE_SIZE = 20 * 1024 * 1024
MAX_IMAGE_PIXELS = 8 * 1024 * 1024

ALLOWED_IMAGE_FORMATS = {
    ".png": "PNG",
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
}


class VisionTool(Tool):
    name = "vision"

    def _resolve_path(self, value: str) -> Path:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Path must be a non-empty string")

        policy = FileAccessPolicy(SANDBOX_DIR)

        try:
            path = policy.resolve_read_path(value)
        except FileNotFoundError:
            raise FileNotFoundError(
                f"File not found: {value}"
            ) from None

        if not path.is_file():
            raise ValueError("Path must point to a file")

        if path.suffix.lower() not in ALLOWED_IMAGE_FORMATS:
            raise ValueError("Unsupported image extension")

        return path

    def _load_image(self, value: str) -> tuple[Path, np.ndarray]:
        path = self._resolve_path(value)

        if path.stat().st_size > MAX_IMAGE_FILE_SIZE:
            raise ValueError("Image file size exceeds limit")

        with path.open("rb") as stream:
            data = stream.read(MAX_IMAGE_FILE_SIZE + 1)

        if len(data) > MAX_IMAGE_FILE_SIZE:
            raise ValueError("Image file size exceeds limit")

        with Image.open(
            BytesIO(data),
            formats=["PNG", "JPEG"],
        ) as image:
            expected = ALLOWED_IMAGE_FORMATS[path.suffix.lower()]

            if image.format != expected:
                raise ValueError("Image format does not match extension")

            width, height = image.size

            if (
                width <= 0
                or height <= 0
                or width * height > MAX_IMAGE_PIXELS
            ):
                raise ValueError("Image pixel limit exceeded")

            rgb = np.asarray(image.convert("RGB"))

        return path, rgb

    async def run(self, request: ToolRequest) -> ToolResult:
        action = request.arguments.get("action")

        try:
            if action == "analyze":
                return self._analyze(
                    request.arguments.get("path")
                )

            if action == "compare":
                return self._compare(
                    request.arguments.get("path1"),
                    request.arguments.get("path2"),
                )

            return self._error(f"Unknown action: {action}")

        except (
            ValueError,
            TypeError,
            OSError,
            SyntaxError,
            RuntimeError,
            Image.DecompressionBombError,
            cv2.error,
        ) as exc:
            return self._error(str(exc))

    def _analyze(self, value: str | None) -> ToolResult:
        path, rgb = self._load_image(value)

        edges = cv2.Canny(rgb, 100, 200)

        return self._success({
            "path": str(path),
            "width": int(rgb.shape[1]),
            "height": int(rgb.shape[0]),
            "channels": int(rgb.shape[2]),
            "mean_rgb": [
                round(float(v), 2)
                for v in rgb.mean(axis=(0, 1))
            ],
            "edge_pixels": int(np.count_nonzero(edges)),
        })

    def _compare(
        self,
        value1: str | None,
        value2: str | None,
    ) -> ToolResult:
        path1, first = self._load_image(value1)
        path2, second = self._load_image(value2)

        identical = (
            first.shape == second.shape
            and np.array_equal(first, second)
        )

        if first.shape != second.shape:
            second = cv2.resize(
                second,
                (first.shape[1], first.shape[0]),
            )

        difference = cv2.absdiff(first, second)

        similarity = 1.0 - float(difference.mean()) / 255.0

        return self._success({
            "identical": bool(identical),
            "similarity": round(max(0.0, similarity), 6),
            "path1": str(path1),
            "path2": str(path2),
        })

    def _success(self, output: dict) -> ToolResult:
        return ToolResult(
            tool=self.name,
            success=True,
            output=output,
        )

    def _error(self, message: str) -> ToolResult:
        return ToolResult(
            tool=self.name,
            success=False,
            error=message,
        )


class WebcamCaptureTool(Tool):
    name = "webcam_capture"

    def __init__(
        self,
        approval_system: ApprovalSystem | None = None,
    ) -> None:
        self.approval_system = approval_system

    @staticmethod
    def _validate_filename(filename: str) -> None:
        if not isinstance(filename, str) or not filename.strip():
            raise ValueError("A valid filename is required")

        if (
            filename.startswith(".")
            or filename.rstrip(" .") != filename
            or PureWindowsPath(filename).is_reserved()
            or any(
                ord(char) < 32 or char in '<>:"/\\|?*'
                for char in filename
            )
        ):
            raise ValueError("Unsafe camera filename")

        if Path(filename).suffix.lower() not in ALLOWED_IMAGE_FORMATS:
            raise ValueError("Unsupported image extension")

    @staticmethod
    def _validate_destination(root: Path, path: Path) -> None:
        if root.resolve() != root:
            raise ValueError("Unsafe vision sandbox")

        if path.exists() or path.is_symlink():
            raise ValueError("Destination file already exists")

        if path.resolve().parent != root:
            raise ValueError("Path is outside the vision sandbox")

    async def run(self, request: ToolRequest) -> ToolResult:
        device = request.arguments.get("device", 0)

        filename = request.arguments.get(
            "filename",
            "webcam_capture.jpg",
        )

        capture = None

        try:
            if (
                type(device) is not int
                or not 0 <= device <= 2147483647
            ):
                return self._error("Invalid camera device")

            self._validate_filename(filename)

            root = SANDBOX_DIR.absolute()
            path = root / filename

            self._validate_destination(root, path)

            if self.approval_system is None:
                return self._error(
                    "Camera capture requires ApprovalSystem"
                )

            decision = await self.approval_system.request(
                reason=f"Access camera {device}: {filename}",
                step_id=request.context.get("step_id", ""),
            )

            if decision != ApprovalDecision.GRANTED:
                return self._error(
                    "Camera capture was not approved"
                )

            self._validate_destination(root, path)

            root.mkdir(parents=True, exist_ok=True)

            capture = cv2.VideoCapture(device)

            if not capture.isOpened():
                return self._error("Camera is unavailable")

            success, frame = capture.read()

            if not success or frame is None:
                return self._error("Camera capture failed")

            if (
                not isinstance(frame, np.ndarray)
                or frame.ndim not in (2, 3)
                or frame.size == 0
                or frame.dtype != np.uint8
            ):
                return self._error("Invalid camera frame")

            height, width = frame.shape[:2]

            if width * height > MAX_IMAGE_PIXELS:
                return self._error("Camera frame pixel limit exceeded")

            extension = path.suffix.lower()

            encoded_ok, encoded = cv2.imencode(
                extension,
                frame,
            )

            if not encoded_ok:
                return self._error(
                    "Failed to encode camera image"
                )

            if encoded.nbytes > MAX_IMAGE_FILE_SIZE:
                return self._error(
                    "Camera image size exceeds limit"
                )

            self._validate_destination(root, path)

            with path.open("xb") as stream:
                stream.write(encoded.tobytes())

            return ToolResult(
                tool=self.name,
                success=True,
                output={"path": str(path)},
            )

        except (
            ValueError,
            TypeError,
            OSError,
            RuntimeError,
            cv2.error,
        ) as exc:
            return self._error(str(exc))

        finally:
            if capture is not None:
                capture.release()

    def _error(self, message: str) -> ToolResult:
        return ToolResult(
            tool=self.name,
            success=False,
            error=message,
        )
