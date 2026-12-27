from __future__ import annotations

import asyncio
import platform
import uuid
import subprocess
import webbrowser
from urllib.parse import urlparse
from pathlib import Path
from os import scandir

from development_manager.security.path_policy import FileAccessPolicy

import psutil
from PIL import ImageGrab

from development_manager.core.tool import Tool, ToolRequest, ToolResult
from development_manager.security.approval_system import (
    ApprovalDecision,
    ApprovalSystem,
)


class WindowsClientTool(Tool):
    """Р В РІР‚ВР В Р’ВµР В Р’В·Р В РЎвЂўР В РЎвЂ”Р В Р’В°Р РЋР С“Р В Р вЂ¦Р В РЎвЂўР В Р’Вµ Р РЋРЎвЂњР В РЎвЂ”Р РЋР вЂљР В Р’В°Р В Р вЂ Р В Р’В»Р В Р’ВµР В Р вЂ¦Р В РЎвЂР В Р’Вµ Р В Р’В»Р В РЎвЂўР В РЎвЂќР В Р’В°Р В Р’В»Р РЋР Р‰Р В Р вЂ¦Р РЋРІР‚в„–Р В РЎВ Windows-Р В РЎвЂќР В РЎвЂўР В РЎВР В РЎвЂ”Р РЋР Р‰Р РЋР вЂ№Р РЋРІР‚С™Р В Р’ВµР РЋР вЂљР В РЎвЂўР В РЎВ."""

    name = "windows_client"

    def __init__(
        self,
        approval_system: ApprovalSystem | None = None,
        *,
        policy: FileAccessPolicy | None = None,
        max_directory_entries: int = 1000,
    ) -> None:
        if (
            type(max_directory_entries) is not int
            or max_directory_entries < 1
        ):
            raise ValueError("Invalid max_directory_entries")

        self.policy = (
            policy if policy is not None
            else FileAccessPolicy(Path.cwd())
        )
        self.max_directory_entries = max_directory_entries
        self._screenshot_workspace = self.policy.resolve_read_path(".")
        self.approval_system = approval_system
        self._ssh_clients = {}

    async def run(self, request: ToolRequest) -> ToolResult:
        operation = request.arguments.get("operation")

        if platform.system() != "Windows":
            return self._error("Windows client is available only on Windows")

        handlers = {
            "system_info": self._system_info,
            "processes": self._processes,
            "services": self._services,
            "launch_app": self._launch_app,
            "open_url": self._open_url,
            "take_screenshot": self._take_screenshot,
            "get_clipboard": self._get_clipboard,
            "set_clipboard": self._set_clipboard,
            "lock_screen": self._lock_screen,
            "power_control": self._power_control,
            "get_active_window": self._get_active_window,
            "window_control": self._window_control,
            "audio_control": self._audio_control,
            "keyboard_input": self._keyboard_input,
            "mouse_control": self._mouse_control,
            "monitor_info": self._monitor_info,
            "start_service": self._start_service,
            "stop_service": self._stop_service,
            "restart_service": self._restart_service,
            "terminate_process": self._terminate_process,
            "list_directory": self._list_directory,
            "remote_connect": self._remote_connect,
            "remote_system_info": self._remote_system_info,
            "remote_execute": self._remote_execute,
            "remote_disconnect": self._remote_disconnect,
        }

        handler = handlers.get(operation)
        if handler is None:
            return self._error(f"Unknown operation: {operation}")

        try:
            return await handler(request)
        except (psutil.Error, OSError, ValueError) as exc:
            return self._error(str(exc))

    async def _system_info(self, request: ToolRequest) -> ToolResult:
        memory = psutil.virtual_memory()
        disk = psutil.disk_usage(Path.cwd().anchor or "C:\\")

        return self._success({
            "computer": platform.node(),
            "system": platform.system(),
            "release": platform.release(),
            "version": platform.version(),
            "architecture": platform.machine(),
            "processor": platform.processor(),
            "cpu_count": psutil.cpu_count(),
            "cpu_percent": psutil.cpu_percent(interval=0.2),
            "memory_total": memory.total,
            "memory_available": memory.available,
            "memory_percent": memory.percent,
            "disk_total": disk.total,
            "disk_free": disk.free,
            "disk_percent": disk.percent,
        })

    async def _processes(self, request: ToolRequest) -> ToolResult:
        processes = []

        for process in psutil.process_iter(
            ["pid", "name", "username", "status", "memory_info"]
        ):
            try:
                info = process.info
                memory = info.get("memory_info")

                processes.append({
                    "pid": info["pid"],
                    "name": info["name"],
                    "username": info["username"],
                    "status": info["status"],
                    "memory": memory.rss if memory else None,
                })
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        return self._success({
            "count": len(processes),
            "processes": processes,
        })

    async def _services(self, request: ToolRequest) -> ToolResult:
        services = []

        for service in psutil.win_service_iter():
            try:
                info = service.as_dict()
                services.append({
                    "name": info.get("name"),
                    "display_name": info.get("display_name"),
                    "status": info.get("status"),
                    "start_type": info.get("start_type"),
                })
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
            except OSError as exc:
                if getattr(exc, "winerror", None) == 2:
                    continue
                raise

        return self._success({
            "count": len(services),
            "services": services,
        })

    async def _start_service(self, request: ToolRequest) -> ToolResult:
        return await self._manage_service(request, "start")

    async def _stop_service(self, request: ToolRequest) -> ToolResult:
        return await self._manage_service(request, "stop")

    async def _restart_service(self, request: ToolRequest) -> ToolResult:
        return await self._manage_service(request, "restart")

    async def _manage_service(
        self,
        request: ToolRequest,
        action: str,
    ) -> ToolResult:
        name = request.arguments.get("name")

        if not isinstance(name, str) or not name.strip():
            return self._error("A valid service 'name' is required")

        if self.approval_system is None:
            return self._error("ApprovalSystem is required")

        decision = await self.approval_system.request(
            reason=f"{action.capitalize()} Windows service: {name}",
            step_id=request.context.get("step_id", ""),
        )

        if decision != ApprovalDecision.GRANTED:
            return self._error("Service operation was not approved")

        service = psutil.win_service_get(name)

        if action == "start":
            service.start()
        elif action == "stop":
            service.stop()
        elif action == "restart":
            service.stop()
            service.start()

        return self._success({
            "name": name,
            "action": action,
            "success": True,
        })

    async def _launch_app(self, request: ToolRequest) -> ToolResult:
        executable = request.arguments.get("executable")
        arguments = request.arguments.get("arguments", [])

        if not isinstance(executable, str) or not executable.strip():
            return self._error("A valid 'executable' is required")

        if (
            not isinstance(arguments, list)
            or not all(isinstance(arg, str) for arg in arguments)
        ):
            return self._error("'arguments' must be a list of strings")

        if self.approval_system is None:
            return self._error("ApprovalSystem is required")

        decision = await self.approval_system.request(
            reason=f"Launch Windows application: {executable}",
            step_id=request.context.get("step_id", ""),
        )

        if decision != ApprovalDecision.GRANTED:
            return self._error("Application launch was not approved")

        process = subprocess.Popen(
            [executable, *arguments],
            shell=False,
        )

        return self._success({
            "executable": executable,
            "pid": process.pid,
            "launched": True,
        })

    async def _open_url(self, request: ToolRequest) -> ToolResult:
        url = request.arguments.get("url")

        if not isinstance(url, str) or not url.strip():
            return self._error("A valid 'url' is required")

        parsed = urlparse(url)

        if (
            parsed.scheme not in ("http", "https")
            or not parsed.netloc
            or parsed.username is not None
            or parsed.password is not None
        ):
            return self._error("Only valid HTTP and HTTPS URLs are allowed")

        if self.approval_system is None:
            return self._error("ApprovalSystem is required")

        decision = await self.approval_system.request(
            reason=f"Open URL in Windows browser: {url}",
            step_id=request.context.get("step_id", ""),
        )

        if decision != ApprovalDecision.GRANTED:
            return self._error("URL opening was not approved")

        opened = webbrowser.open(url)

        if not opened:
            return self._error("Failed to open URL")

        return self._success({
            "url": url,
            "opened": True,
        })

    async def _take_screenshot(
        self,
        request: ToolRequest,
    ) -> ToolResult:
        from pathlib import PureWindowsPath

        filename = request.arguments.get("filename", "screenshot.png")

        if not isinstance(filename, str) or not filename:
            return self._error("A valid filename is required")

        if (
            len(filename) > 128
            or filename != filename.strip()
            or filename.startswith(".")
            or any(
                char in '<>:"/\\|?*' or ord(char) < 32 or ord(char) == 127
                for char in filename
            )
            or Path(filename).suffix.casefold() != ".png"
            or PureWindowsPath(filename).is_reserved()
        ):
            return self._error("Invalid screenshot filename")

        root = self._screenshot_workspace
        project_dir = root / "development_manager"
        storage_dir = project_dir / "storage"
        sandbox = storage_dir / "screenshots"
        path = sandbox / filename

        def validate_destination():
            if not root.is_dir():
                raise ValueError("Screenshot workspace is unavailable")

            for directory in (
                root,
                project_dir,
                storage_dir,
                sandbox,
            ):
                if directory.is_symlink() or directory.is_junction():
                    raise ValueError("Screenshot directory link is forbidden")

                if directory.exists() and not directory.is_dir():
                    raise ValueError("Invalid screenshot directory")

                if directory.resolve() != directory:
                    raise ValueError("Screenshot directory was redirected")

            if path.exists() or path.is_symlink() or path.is_junction():
                raise ValueError("Screenshot destination already exists")

            if not path.resolve().is_relative_to(sandbox):
                raise ValueError("Path is outside screenshot sandbox")

        try:
            validate_destination()
        except (ValueError, OSError) as exc:
            return self._error(str(exc))

        if self.approval_system is None:
            return self._error("ApprovalSystem is required")

        decision = await self.approval_system.request(
            reason=f"Capture Windows screen: {filename}",
            step_id=request.context.get("step_id", ""),
        )

        if decision != ApprovalDecision.GRANTED:
            return self._error("Screenshot capture was not approved")

        try:
            validate_destination()

            sandbox.mkdir(parents=True, exist_ok=True)

            validate_destination()

            stream = path.open("xb")

            try:
                with stream:
                    image = ImageGrab.grab()
                    image.save(stream, format="PNG")

            except Exception:
                path.unlink(missing_ok=True)
                raise

        except (ValueError, OSError) as exc:
            return self._error(str(exc))

        return self._success({
            "path": str(path),
            "width": image.width,
            "height": image.height,
            "captured": True,
        })

    async def _get_clipboard(self, request: ToolRequest) -> ToolResult:
        if self.approval_system is None:
            return self._error("ApprovalSystem is required")

        decision = await self.approval_system.request(
            reason="Read Windows clipboard",
            step_id=request.context.get("step_id", ""),
        )

        if decision != ApprovalDecision.GRANTED:
            return self._error("Clipboard access was not approved")

        result = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "Get-Clipboard -Raw",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            shell=False,
        )

        if result.returncode != 0:
            return self._error(
                result.stderr.strip() or "Failed to read clipboard"
            )

        return self._success({
            "text": result.stdout,
            "read": True,
        })

    async def _set_clipboard(self, request: ToolRequest) -> ToolResult:
        text = request.arguments.get("text")

        if not isinstance(text, str):
            return self._error("A valid 'text' string is required")

        if self.approval_system is None:
            return self._error("ApprovalSystem is required")

        decision = await self.approval_system.request(
            reason="Write text to Windows clipboard",
            step_id=request.context.get("step_id", ""),
        )

        if decision != ApprovalDecision.GRANTED:
            return self._error("Clipboard write was not approved")

        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", "$input | Set-Clipboard"],
            input=text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            shell=False,
        )

        if result.returncode != 0:
            return self._error(
                result.stderr.strip() or "Failed to write clipboard"
            )

        return self._success({
            "written": True,
            "length": len(text),
        })

    async def _power_control(self, request: ToolRequest) -> ToolResult:
        action = request.arguments.get("action")
        commands = {
            "shutdown": ["shutdown.exe", "/s", "/t", "60"],
            "restart": ["shutdown.exe", "/r", "/t", "60"],
            "sleep": ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"],
            "cancel_shutdown": ["shutdown.exe", "/a"],
        }

        command = commands.get(action)
        if command is None:
            return self._error(
                "Invalid action. Expected shutdown, restart, sleep, or cancel_shutdown"
            )

        if self.approval_system is None:
            return self._error("ApprovalSystem is required")

        decision = await self.approval_system.request(
            reason=f"Windows power control: {action}",
            step_id=request.context.get("step_id", ""),
        )
        if decision != ApprovalDecision.GRANTED:
            return self._error(f"Power control action '{action}' was not approved")

        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            shell=False,
        )
        if result.returncode != 0:
            return self._error(
                result.stderr.strip() or f"Power control action '{action}' failed"
            )

        return self._success({
            "action": action,
            "scheduled": action in {"shutdown", "restart"},
            "delay_seconds": 60 if action in {"shutdown", "restart"} else 0,
        })

    async def _lock_screen(self, request: ToolRequest) -> ToolResult:
        if self.approval_system is None:
            return self._error("ApprovalSystem is required")

        decision = await self.approval_system.request(
            reason="Lock Windows workstation",
            step_id=request.context.get("step_id", ""),
        )

        if decision != ApprovalDecision.GRANTED:
            return self._error("Screen lock was not approved")

        import ctypes

        result = ctypes.windll.user32.LockWorkStation()

        if not result:
            return self._error("Failed to lock Windows workstation")

        return self._success({
            "locked": True,
        })

    async def _get_active_window(self, request: ToolRequest) -> ToolResult:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32

        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return self._error("No active window found")

        length = user32.GetWindowTextLengthW(hwnd)
        title_buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, title_buffer, length + 1)

        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))

        process_name = None
        try:
            process_name = psutil.Process(pid.value).name()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass

        return self._success({
            "title": title_buffer.value,
            "pid": pid.value,
            "process_name": process_name,
        })


    async def _keyboard_input(self, request: ToolRequest) -> ToolResult:
        text = request.arguments.get("text")

        if not isinstance(text, str) or not text:
            return self._error("A non-empty 'text' string is required")

        if len(text) > 1000:
            return self._error("Text must not exceed 1000 characters")

        if self.approval_system is None:
            return self._error("ApprovalSystem is required")

        decision = await self.approval_system.request(
            reason=f"Type text using Windows keyboard ({len(text)} characters)",
            step_id=request.context.get("step_id", ""),
        )

        if decision != ApprovalDecision.GRANTED:
            return self._error("Keyboard input was not approved")

        import ctypes
        from ctypes import wintypes

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [
                ("wVk", wintypes.WORD),
                ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
            ]

        class INPUT_UNION(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT)]

        class INPUT(ctypes.Structure):
            _fields_ = [
                ("type", wintypes.DWORD),
                ("union", INPUT_UNION),
            ]

        KEYEVENTF_UNICODE = 0x0004
        KEYEVENTF_KEYUP = 0x0002
        INPUT_KEYBOARD = 1

        user32 = ctypes.windll.user32
        sent = 0

        for character in text:
            inputs = (INPUT * 2)()
            inputs[0].type = INPUT_KEYBOARD
            inputs[0].union.ki = KEYBDINPUT(
                0, ord(character), KEYEVENTF_UNICODE, 0, None
            )
            inputs[1].type = INPUT_KEYBOARD
            inputs[1].union.ki = KEYBDINPUT(
                0, ord(character), KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, None
            )

            result = user32.SendInput(2, inputs, ctypes.sizeof(INPUT))
            if result != 2:
                return self._error(
                    f"Keyboard input partially completed: {sent} characters sent"
                )

            sent += 1

        return self._success({
            "typed": True,
            "characters": sent,
        })


    async def _mouse_control(self, request: ToolRequest) -> ToolResult:
        action = request.arguments.get("action")
        x = request.arguments.get("x")
        y = request.arguments.get("y")

        if action not in ("move", "click", "scroll"):
            return self._error("Action must be move, click, or scroll")

        if action in ("move", "click"):
            if (
                not isinstance(x, int)
                or isinstance(x, bool)
                or not isinstance(y, int)
                or isinstance(y, bool)
                or x < 0
                or y < 0
            ):
                return self._error("Valid non-negative integer x and y are required")

        button = request.arguments.get("button", "left")
        if action == "click" and button not in ("left", "right", "middle"):
            return self._error("Button must be left, right, or middle")

        amount = request.arguments.get("amount", 0)
        if action == "scroll" and (
            not isinstance(amount, int)
            or isinstance(amount, bool)
            or amount == 0
            or abs(amount) > 10
        ):
            return self._error("Scroll amount must be an integer from -10 to 10, excluding 0")

        if self.approval_system is None:
            return self._error("ApprovalSystem is required")

        decision = await self.approval_system.request(
            reason=f"Windows mouse action: {action}",
            step_id=request.context.get("step_id", ""),
        )

        if decision != ApprovalDecision.GRANTED:
            return self._error("Mouse control was not approved")

        import ctypes

        user32 = ctypes.windll.user32

        if action == "move":
            success = user32.SetCursorPos(x, y)
            if not success:
                return self._error("Failed to move mouse cursor")

        elif action == "click":
            if not user32.SetCursorPos(x, y):
                return self._error("Failed to move mouse cursor")

            flags = {
                "left": (0x0002, 0x0004),
                "right": (0x0008, 0x0010),
                "middle": (0x0020, 0x0040),
            }
            down, up = flags[button]
            user32.mouse_event(down, 0, 0, 0, 0)
            user32.mouse_event(up, 0, 0, 0, 0)

        else:
            user32.mouse_event(0x0800, 0, 0, amount * 120, 0)

        return self._success({
            "action": action,
            "x": x if action != "scroll" else None,
            "y": y if action != "scroll" else None,
            "button": button if action == "click" else None,
            "amount": amount if action == "scroll" else None,
            "success": True,
        })


    async def _monitor_info(self, request: ToolRequest) -> ToolResult:
        import win32api
        import win32con

        monitors = []

        for handle in win32api.EnumDisplayMonitors():
            info = win32api.GetMonitorInfo(handle[0])
            left, top, right, bottom = info["Monitor"]
            work_left, work_top, work_right, work_bottom = info["Work"]

            monitors.append({
                "device": info["Device"],
                "is_primary": bool(
                    info["Flags"] & win32con.MONITORINFOF_PRIMARY
                ),
                "x": left,
                "y": top,
                "width": right - left,
                "height": bottom - top,
                "work_area": {
                    "x": work_left,
                    "y": work_top,
                    "width": work_right - work_left,
                    "height": work_bottom - work_top,
                },
            })

        return self._success({
            "count": len(monitors),
            "monitors": monitors,
        })

    async def _terminate_process(
        self,
        request: ToolRequest,
    ) -> ToolResult:
        pid = request.arguments.get("pid")

        if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
            return self._error("A valid positive integer 'pid' is required")

        if self.approval_system is None:
            return self._error("ApprovalSystem is required")

        decision = await self.approval_system.request(
            reason=f"Terminate Windows process PID {pid}",
            step_id=request.context.get("step_id", ""),
        )

        if decision != ApprovalDecision.GRANTED:
            return self._error("Process termination was not approved")

        process = psutil.Process(pid)
        process.terminate()

        return self._success({
            "pid": pid,
            "terminated": True,
        })

    async def _list_directory(
        self,
        request: ToolRequest,
    ) -> ToolResult:
        raw_path = request.arguments.get("path")

        if not raw_path:
            return self._error("Argument 'path' is required")

        try:
            path = self.policy.resolve_read_path(raw_path)

            if not path.is_dir():
                return self._error("Path is not a directory")

            entries = []
            visited = 0

            with scandir(path) as items:
                for entry in items:
                    visited += 1

                    if visited > self.max_directory_entries:
                        return self._error(
                            "Directory entries limit exceeded"
                        )

                    item = Path(entry.path)

                    if entry.is_symlink() or item.is_junction():
                        continue

                    try:
                        self.policy.resolve_read_path(item)
                    except (PermissionError, FileNotFoundError, ValueError):
                        continue

                    entries.append({
                        "name": entry.name,
                        "is_directory": entry.is_dir(
                            follow_symlinks=False
                        ),
                        "is_file": entry.is_file(
                            follow_symlinks=False
                        ),
                    })

        except (ValueError, OSError) as exc:
            return self._error(str(exc))

        return self._success({
            "path": str(path),
            "count": len(entries),
            "entries": entries,
        })


    async def _audio_control(self, request: ToolRequest) -> ToolResult:
        action = request.arguments.get("action")

        if action not in ("get_volume", "set_volume", "mute", "unmute"):
            return self._error(
                "Action must be get_volume, set_volume, mute, or unmute"
            )

        from pycaw.pycaw import AudioUtilities

        device = AudioUtilities.GetSpeakers()
        volume = device.EndpointVolume

        if action == "get_volume":
            return self._success({
                "volume": round(volume.GetMasterVolumeLevelScalar() * 100),
                "muted": bool(volume.GetMute()),
            })

        if action == "set_volume":
            level = request.arguments.get("volume")
            if (
                not isinstance(level, (int, float))
                or isinstance(level, bool)
                or not 0 <= level <= 100
            ):
                return self._error("Volume must be a number from 0 to 100")

        if self.approval_system is None:
            return self._error("ApprovalSystem is required")

        decision = await self.approval_system.request(
            reason=f"Windows audio control: {action}",
            step_id=request.context.get("step_id", ""),
        )
        if decision != ApprovalDecision.GRANTED:
            return self._error("Audio control was not approved")

        if action == "set_volume":
            volume.SetMasterVolumeLevelScalar(level / 100, None)
        elif action == "mute":
            volume.SetMute(1, None)
        elif action == "unmute":
            volume.SetMute(0, None)

        return self._success({
            "action": action,
            "volume": round(volume.GetMasterVolumeLevelScalar() * 100),
            "muted": bool(volume.GetMute()),
            "success": True,
        })

    async def _window_control(self, request: ToolRequest) -> ToolResult:
        action = request.arguments.get("action")
        allowed_actions = ("minimize", "maximize", "restore", "close", "focus", "move", "resize")

        if action not in allowed_actions:
            return self._error(
                "Action must be minimize, maximize, restore, close, focus, move, or resize"
            )

        hwnd = request.arguments.get("hwnd")
        title = request.arguments.get("title")

        if hwnd is not None and (
            not isinstance(hwnd, int) or isinstance(hwnd, bool) or hwnd <= 0
        ):
            return self._error("hwnd must be a positive integer")

        if title is not None and (not isinstance(title, str) or not title.strip()):
            return self._error("title must be a non-empty string")

        if hwnd is None and title is None:
            import ctypes
            hwnd = ctypes.windll.user32.GetForegroundWindow()

        if action in ("move", "resize"):
            x = request.arguments.get("x")
            y = request.arguments.get("y")
            if any(not isinstance(v, int) or isinstance(v, bool) for v in (x, y)):
                return self._error("Integer x and y coordinates are required")

            if action == "resize":
                width = request.arguments.get("width")
                height = request.arguments.get("height")
                if any(
                    not isinstance(v, int) or isinstance(v, bool) or v <= 0
                    for v in (width, height)
                ):
                    return self._error("Positive integer width and height are required")

        if self.approval_system is None:
            return self._error("ApprovalSystem is required")

        decision = await self.approval_system.request(
            reason=f"Windows window control: {action}",
            step_id=request.context.get("step_id", ""),
        )
        if decision != ApprovalDecision.GRANTED:
            return self._error("Window control was not approved")

        import ctypes
        user32 = ctypes.windll.user32

        if title is not None:
            hwnd = user32.FindWindowW(None, title)

        if not hwnd or not user32.IsWindow(hwnd):
            return self._error("Target window not found")

        if action == "minimize":
            user32.ShowWindow(hwnd, 6)
        elif action == "maximize":
            user32.ShowWindow(hwnd, 3)
        elif action == "restore":
            user32.ShowWindow(hwnd, 9)
        elif action == "focus":
            user32.ShowWindow(hwnd, 9)
            if not user32.SetForegroundWindow(hwnd):
                return self._error("Failed to focus target window")
        elif action == "close":
            user32.PostMessageW(hwnd, 0x0010, 0, 0)
        elif action == "move":
            if not user32.SetWindowPos(hwnd, 0, x, y, 0, 0, 0x0001 | 0x0004):
                return self._error("Failed to move target window")
        elif action == "resize":
            if not user32.SetWindowPos(hwnd, 0, 0, 0, width, height, 0x0002 | 0x0004):
                return self._error("Failed to resize target window")

        return self._success({
            "action": action,
            "hwnd": int(hwnd),
            "success": True,
        })


    async def _remote_connect(self, request: ToolRequest) -> ToolResult:
        import paramiko

        args = request.arguments
        host = str(args.get("host", "")).strip()
        username = str(args.get("username", "")).strip()
        password = args.get("password")
        key_filename = args.get("key_filename")
        passphrase = args.get("passphrase")
        port = args.get("port", 22)
        timeout = args.get("timeout", 10)

        if not host or not username:
            return self._error("SSH host and username are required")
        if not password and not key_filename:
            return self._error("SSH password or key_filename is required")
        if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
            return self._error("Invalid SSH port")
        if not isinstance(timeout, (int, float)) or not 1 <= timeout <= 60:
            return self._error("SSH timeout must be between 1 and 60 seconds")

        if self.approval_system is None:
            return self._error("ApprovalSystem is required")

        decision = await self.approval_system.request(
            reason=f"Connect to remote SSH host {host}:{port} as {username}",
            step_id=request.context.get("step_id", ""),
        )

        if decision != ApprovalDecision.GRANTED:
            return self._error("SSH connection was not approved")

        client = paramiko.SSHClient()
        client.load_system_host_keys()
        client.set_missing_host_key_policy(paramiko.RejectPolicy())

        try:
            await asyncio.to_thread(
                client.connect,
                hostname=host,
                port=port,
                username=username,
                password=password,
                key_filename=key_filename,
                passphrase=passphrase,
                timeout=timeout,
                banner_timeout=timeout,
                auth_timeout=timeout,
                allow_agent=False,
                look_for_keys=False,
            )
            session_id = str(uuid.uuid4())
            self._ssh_clients[session_id] = client
            return self._success({
                "session_id": session_id,
                "host": host,
                "port": port,
                "username": username,
                "connected": True,
            })
        except Exception as exc:
            await asyncio.to_thread(client.close)
            return self._error(f"SSH connection failed: {exc}")

    async def _remote_system_info(self, request: ToolRequest) -> ToolResult:
        session_id = request.arguments.get("session_id")
        client = self._ssh_clients.get(session_id)
        if client is None:
            return self._error("SSH session not found")

        try:
            output = await asyncio.to_thread(
                self._remote_exec_sync,
                client,
                "hostname; whoami;",
                10,
            )
            return self._success(output)
        except Exception as exc:
            return self._error(f"Remote system info failed: {exc}")

    async def _remote_execute(self, request: ToolRequest) -> ToolResult:
        session_id = request.arguments.get("session_id")
        command = request.arguments.get("command")
        timeout = request.arguments.get("timeout", 30)

        client = self._ssh_clients.get(session_id)
        if client is None:
            return self._error("SSH session not found")
        if not isinstance(command, str) or not command.strip():
            return self._error("A non-empty command is required")
        if len(command) > 4096:
            return self._error("Command exceeds 4096 characters")
        if not isinstance(timeout, (int, float)) or not 1 <= timeout <= 120:
            return self._error("Command timeout must be between 1 and 120 seconds")
        if self.approval_system is None:
            return self._error("ApprovalSystem is required for remote commands")

        decision = await self.approval_system.request(
            reason=f"Remote SSH command on session {session_id}",
            step_id=request.context.get("step_id", ""),
        )
        if decision != ApprovalDecision.GRANTED:
            return self._error("Remote command was not approved")

        try:
            output = await asyncio.wait_for(
                asyncio.to_thread(
                    self._remote_exec_sync,
                    client,
                    command,
                    timeout,
                ),
                timeout=timeout + 5,
            )
            return self._success(output)
        except asyncio.TimeoutError:
            return self._error("Remote command timed out")
        except Exception as exc:
            return self._error(f"Remote command failed: {exc}")

    async def _remote_disconnect(self, request: ToolRequest) -> ToolResult:
        session_id = request.arguments.get("session_id")
        client = self._ssh_clients.pop(session_id, None)
        if client is None:
            return self._error("SSH session not found")

        try:
            await asyncio.to_thread(client.close)
            return self._success({
                "session_id": session_id,
                "disconnected": True,
            })
        except Exception as exc:
            return self._error(f"SSH disconnect failed: {exc}")

    @staticmethod
    def _remote_exec_sync(client, command: str, timeout: float) -> dict:
        import time

        stdin, stdout, stderr = client.exec_command(
            command,
            timeout=timeout,
            get_pty=False,
        )
        channel = stdout.channel
        channel.settimeout(1.0)

        stdout_data = bytearray()
        stderr_data = bytearray()
        deadline = time.monotonic() + timeout

        try:
            while True:
                if time.monotonic() >= deadline:
                    raise TimeoutError("Remote command timed out")

                while channel.recv_ready():
                    chunk = channel.recv(32768)
                    if not chunk:
                        break
                    stdout_data.extend(chunk)

                while channel.recv_stderr_ready():
                    chunk = channel.recv_stderr(32768)
                    if not chunk:
                        break
                    stderr_data.extend(chunk)

                if channel.exit_status_ready():
                    while channel.recv_ready():
                        stdout_data.extend(channel.recv(32768))
                    while channel.recv_stderr_ready():
                        stderr_data.extend(channel.recv_stderr(32768))
                    break

                time.sleep(0.02)

            exit_code = channel.recv_exit_status()
            return {
                "stdout": stdout_data[:65536].decode("utf-8", errors="replace"),
                "stderr": stderr_data[:65536].decode("utf-8", errors="replace"),
                "exit_code": exit_code,
            }
        finally:
            channel.close()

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
