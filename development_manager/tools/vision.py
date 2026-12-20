from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from development_manager.core.tool import Tool, ToolRequest, ToolResult


SANDBOX_DIR = Path("development_manager/storage/vision").resolve()


class VisionTool(Tool):
    name = "vision"

    def _resolve_path(self, value: str) -> Path:
        root = SANDBOX_DIR.resolve()
        path = (root / value).resolve()

        if not path.is_relative_to(root):
            raise ValueError("Path is outside the vision sandbox")

        if not path.is_file():
            raise FileNotFoundError(f"File not found: {value}")

        return path

    async def run(self, request: ToolRequest) -> ToolResult:
        action = request.arguments.get("action")

        try:
            if action == "analyze":
                return self._analyze(request.arguments.get("path"))

            if action == "compare":
                return self._compare(
                    request.arguments.get("path1"),
                    request.arguments.get("path2"),
                )

            return self._error(f"Unknown action: {action}")

        except (ValueError, FileNotFoundError, OSError) as exc:
            return self._error(str(exc))

    def _analyze(self, value: str | None) -> ToolResult:
        if not value:
            return self._error("Argument 'path' is required")

        path = self._resolve_path(value)

        with Image.open(path) as image:
            rgb = np.asarray(image.convert("RGB"))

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
        if not value1 or not value2:
            return self._error("Arguments 'path1' and 'path2' are required")

        path1 = self._resolve_path(value1)
        path2 = self._resolve_path(value2)

        with Image.open(path1) as image:
            first = np.asarray(image.convert("RGB"))

        with Image.open(path2) as image:
            second = np.asarray(image.convert("RGB"))

        identical = (
            first.shape == second.shape
            and np.array_equal(first, second)
        )

        if first.shape != second.shape:
            second = cv2.resize(
                second,
                (first.shape[1], first.shape[0]),
            )

        difference = np.abs(
            first.astype(np.float32)
            - second.astype(np.float32)
        )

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

    async def run(self, request: ToolRequest) -> ToolResult:
        device = request.arguments.get("device", 0)
        capture = None

        try:
            SANDBOX_DIR.mkdir(parents=True, exist_ok=True)

            capture = cv2.VideoCapture(device)

            if not capture.isOpened():
                return self._error("Camera is unavailable")

            success, frame = capture.read()

            if not success or frame is None:
                return self._error("Camera capture failed")

            filename = request.arguments.get(
                "filename",
                "webcam_capture.jpg",
            )

            path = (SANDBOX_DIR / filename).resolve()

            if not path.is_relative_to(SANDBOX_DIR.resolve()):
                return self._error("Path is outside the vision sandbox")

            if not cv2.imwrite(str(path), frame):
                return self._error("Failed to save camera image")

            return ToolResult(
                tool=self.name,
                success=True,
                output={"path": str(path)},
            )

        except (ValueError, OSError, cv2.error) as exc:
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
