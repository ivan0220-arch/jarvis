import platform
from pathlib import Path

import pytest

from development_manager.core.tool import ToolRequest
from development_manager.security.approval_system import (
    ApprovalDecision,
    ApprovalSystem,
)
from development_manager.tools.windows_client import WindowsClientTool


@pytest.fixture
def windows_tool():
    return WindowsClientTool()


@pytest.mark.asyncio
async def test_system_info(windows_tool):
    if platform.system() != "Windows":
        pytest.skip("Windows only")

    result = await windows_tool.run(ToolRequest(
        name="windows_client",
        arguments={"operation": "system_info"},
    ))

    assert result.success is True
    assert result.output["system"] == "Windows"
    assert result.output["cpu_count"] > 0


@pytest.mark.asyncio
async def test_processes(windows_tool):
    if platform.system() != "Windows":
        pytest.skip("Windows only")

    result = await windows_tool.run(ToolRequest(
        name="windows_client",
        arguments={"operation": "processes"},
    ))

    assert result.success is True
    assert result.output["count"] > 0


@pytest.mark.asyncio
async def test_services(windows_tool):
    if platform.system() != "Windows":
        pytest.skip("Windows only")

    result = await windows_tool.run(ToolRequest(
        name="windows_client",
        arguments={"operation": "services"},
    ))

    assert result.success is True
    assert result.output["count"] >= 0


@pytest.mark.asyncio
async def test_list_directory(windows_tool, tmp_path):
    windows_tool.policy = FileAccessPolicy(tmp_path)
    (tmp_path / "test.txt").write_text("test", encoding="utf-8")

    result = await windows_tool.run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "list_directory",
            "path": str(tmp_path),
        },
    ))

    assert result.success is True
    assert result.output["count"] == 1
    assert result.output["entries"][0]["name"] == "test.txt"


@pytest.mark.asyncio
async def test_list_directory_missing_path(windows_tool):
    result = await windows_tool.run(ToolRequest(
        name="windows_client",
        arguments={"operation": "list_directory"},
    ))

    assert result.success is False
    assert "path" in result.error.lower()


@pytest.mark.asyncio
async def test_unknown_operation(windows_tool):
    result = await windows_tool.run(ToolRequest(
        name="windows_client",
        arguments={"operation": "unknown"},
    ))

    assert result.success is False


@pytest.mark.asyncio
async def test_terminate_requires_approval_system():
    tool = WindowsClientTool()

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "terminate_process",
            "pid": 12345,
        },
    ))

    assert result.success is False
    assert "ApprovalSystem" in result.error


@pytest.mark.asyncio
async def test_terminate_rejected_without_termination(monkeypatch):
    approval = ApprovalSystem()
    tool = WindowsClientTool(approval_system=approval)

    async def reject_request(**kwargs):
        return ApprovalDecision.REJECTED

    monkeypatch.setattr(approval, "request", reject_request)

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "terminate_process",
            "pid": 12345,
        },
    ))

    assert result.success is False
    assert "not approved" in result.error.lower()


@pytest.mark.asyncio
async def test_terminate_invalid_pid(windows_tool):
    result = await windows_tool.run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "terminate_process",
            "pid": -1,
        },
    ))

    assert result.success is False
    assert "pid" in result.error.lower()


@pytest.mark.asyncio
async def test_service_start_approved(monkeypatch):
    approval = ApprovalSystem()
    tool = WindowsClientTool(approval_system=approval)
    calls = []

    async def grant_request(**kwargs):
        return ApprovalDecision.GRANTED

    class FakeService:
        def start(self):
            calls.append("start")

    monkeypatch.setattr(approval, "request", grant_request)
    monkeypatch.setattr(
        "development_manager.tools.windows_client.psutil.win_service_get",
        lambda name: FakeService(),
    )

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={"operation": "start_service", "name": "TestService"},
    ))

    assert result.success is True
    assert calls == ["start"]


@pytest.mark.asyncio
async def test_service_stop_approved(monkeypatch):
    approval = ApprovalSystem()
    tool = WindowsClientTool(approval_system=approval)
    calls = []

    async def grant_request(**kwargs):
        return ApprovalDecision.GRANTED

    class FakeService:
        def stop(self):
            calls.append("stop")

    monkeypatch.setattr(approval, "request", grant_request)
    monkeypatch.setattr(
        "development_manager.tools.windows_client.psutil.win_service_get",
        lambda name: FakeService(),
    )

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={"operation": "stop_service", "name": "TestService"},
    ))

    assert result.success is True
    assert calls == ["stop"]


@pytest.mark.asyncio
async def test_service_restart_approved(monkeypatch):
    approval = ApprovalSystem()
    tool = WindowsClientTool(approval_system=approval)
    calls = []

    async def grant_request(**kwargs):
        return ApprovalDecision.GRANTED

    class FakeService:
        def stop(self):
            calls.append("stop")

        def start(self):
            calls.append("start")

    monkeypatch.setattr(approval, "request", grant_request)
    monkeypatch.setattr(
        "development_manager.tools.windows_client.psutil.win_service_get",
        lambda name: FakeService(),
    )

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={"operation": "restart_service", "name": "TestService"},
    ))

    assert result.success is True
    assert calls == ["stop", "start"]


@pytest.mark.asyncio
async def test_service_operation_rejected(monkeypatch):
    approval = ApprovalSystem()
    tool = WindowsClientTool(approval_system=approval)

    async def reject_request(**kwargs):
        return ApprovalDecision.REJECTED

    monkeypatch.setattr(approval, "request", reject_request)

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={"operation": "stop_service", "name": "TestService"},
    ))

    assert result.success is False
    assert "not approved" in result.error.lower()


@pytest.mark.asyncio
async def test_service_operation_requires_approval():
    tool = WindowsClientTool()

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={"operation": "start_service", "name": "TestService"},
    ))

    assert result.success is False
    assert "ApprovalSystem" in result.error

@pytest.mark.asyncio
async def test_launch_app_approved(monkeypatch):
    approval = ApprovalSystem()
    tool = WindowsClientTool(approval_system=approval)
    calls = []

    async def grant_request(**kwargs):
        return ApprovalDecision.GRANTED

    class FakeProcess:
        pid = 1234

    def fake_popen(command, shell):
        calls.append((command, shell))
        return FakeProcess()

    monkeypatch.setattr(approval, "request", grant_request)
    monkeypatch.setattr(
        "development_manager.tools.windows_client.subprocess.Popen",
        fake_popen,
    )

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "launch_app",
            "executable": "notepad.exe",
            "arguments": ["test.txt"],
        },
    ))

    assert result.success is True
    assert result.output["pid"] == 1234
    assert calls == [(["notepad.exe", "test.txt"], False)]


@pytest.mark.asyncio
async def test_launch_app_rejected(monkeypatch):
    approval = ApprovalSystem()
    tool = WindowsClientTool(approval_system=approval)

    async def reject_request(**kwargs):
        return ApprovalDecision.REJECTED

    monkeypatch.setattr(approval, "request", reject_request)

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "launch_app",
            "executable": "notepad.exe",
        },
    ))

    assert result.success is False
    assert "not approved" in result.error.lower()


@pytest.mark.asyncio
async def test_launch_app_requires_approval():
    tool = WindowsClientTool()

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "launch_app",
            "executable": "notepad.exe",
        },
    ))

    assert result.success is False
    assert "ApprovalSystem" in result.error

@pytest.mark.asyncio
async def test_open_url_approved(monkeypatch):
    approval = ApprovalSystem()
    tool = WindowsClientTool(approval_system=approval)
    calls = []

    async def grant_request(**kwargs):
        return ApprovalDecision.GRANTED

    def fake_open(url):
        calls.append(url)
        return True

    monkeypatch.setattr(approval, "request", grant_request)
    monkeypatch.setattr(
        "development_manager.tools.windows_client.webbrowser.open",
        fake_open,
    )

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "open_url",
            "url": "https://example.com",
        },
    ))

    assert result.success is True
    assert result.output["opened"] is True
    assert calls == ["https://example.com"]


@pytest.mark.asyncio
async def test_open_url_rejected(monkeypatch):
    approval = ApprovalSystem()
    tool = WindowsClientTool(approval_system=approval)

    async def reject_request(**kwargs):
        return ApprovalDecision.REJECTED

    monkeypatch.setattr(approval, "request", reject_request)

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "open_url",
            "url": "https://example.com",
        },
    ))

    assert result.success is False
    assert "not approved" in result.error.lower()


@pytest.mark.asyncio
async def test_open_url_requires_approval():
    tool = WindowsClientTool()

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "open_url",
            "url": "https://example.com",
        },
    ))

    assert result.success is False
    assert "ApprovalSystem" in result.error


@pytest.mark.asyncio
async def test_open_url_rejects_invalid_scheme(windows_tool):
    result = await windows_tool.run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "open_url",
            "url": "file:///C:/Windows/win.ini",
        },
    ))

    assert result.success is False
    assert "HTTP" in result.error


@pytest.mark.asyncio
async def test_open_url_rejects_invalid_url(windows_tool):
    result = await windows_tool.run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "open_url",
            "url": "not-a-url",
        },
    ))

    assert result.success is False
    assert "HTTP" in result.error

@pytest.mark.asyncio
async def test_take_screenshot_approved(monkeypatch, tmp_path):
    from PIL import Image

    monkeypatch.chdir(tmp_path)
    approval = ApprovalSystem()
    tool = WindowsClientTool(approval_system=approval)

    async def grant_request(**kwargs):
        return ApprovalDecision.GRANTED

    class FakeImage:
        width = 1920
        height = 1080

        def save(self, destination, **kwargs):
            destination.write(b"fake-image")

    monkeypatch.setattr(approval, "request", grant_request)
    monkeypatch.setattr(
        "development_manager.tools.windows_client.ImageGrab.grab",
        lambda: FakeImage(),
    )


    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "take_screenshot",
            "filename": "test.png",
        },
    ))

    assert result.success is True
    assert result.output["width"] == 1920
    assert result.output["height"] == 1080
    assert Path(result.output["path"]).is_file()


@pytest.mark.asyncio
async def test_take_screenshot_rejected(monkeypatch):
    approval = ApprovalSystem()
    tool = WindowsClientTool(approval_system=approval)

    async def reject_request(**kwargs):
        return ApprovalDecision.REJECTED

    monkeypatch.setattr(approval, "request", reject_request)

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "take_screenshot",
            "filename": "test.png",
        },
    ))

    assert result.success is False
    assert "not approved" in result.error.lower()


@pytest.mark.asyncio
async def test_take_screenshot_requires_approval():
    tool = WindowsClientTool()

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "take_screenshot",
        },
    ))

    assert result.success is False
    assert "ApprovalSystem" in result.error



@pytest.mark.asyncio
async def test_get_clipboard_approved(monkeypatch):
    approval = ApprovalSystem()
    tool = WindowsClientTool(approval_system=approval)

    async def grant_request(**kwargs):
        return ApprovalDecision.GRANTED

    class FakeResult:
        returncode = 0
        stdout = "clipboard text"
        stderr = ""

    monkeypatch.setattr(approval, "request", grant_request)
    monkeypatch.setattr(
        "development_manager.tools.windows_client.subprocess.run",
        lambda *args, **kwargs: FakeResult(),
    )

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={"operation": "get_clipboard"},
    ))

    assert result.success is True
    assert result.output["text"] == "clipboard text"


@pytest.mark.asyncio
async def test_get_clipboard_rejected(monkeypatch):
    approval = ApprovalSystem()
    tool = WindowsClientTool(approval_system=approval)

    async def reject_request(**kwargs):
        return ApprovalDecision.REJECTED

    monkeypatch.setattr(approval, "request", reject_request)

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={"operation": "get_clipboard"},
    ))

    assert result.success is False
    assert "not approved" in result.error.lower()


@pytest.mark.asyncio
async def test_get_clipboard_requires_approval():
    tool = WindowsClientTool()

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={"operation": "get_clipboard"},
    ))

    assert result.success is False
    assert "ApprovalSystem" in result.error


@pytest.mark.asyncio
async def test_set_clipboard_approved(monkeypatch):
    approval = ApprovalSystem()
    tool = WindowsClientTool(approval_system=approval)

    async def grant_request(**kwargs):
        return ApprovalDecision.GRANTED

    class FakeResult:
        returncode = 0
        stdout = ""
        stderr = ""

    captured = {}

    def fake_run(*args, **kwargs):
        captured.update(kwargs)
        return FakeResult()

    monkeypatch.setattr(approval, "request", grant_request)
    monkeypatch.setattr(
        "development_manager.tools.windows_client.subprocess.run",
        fake_run,
    )

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "set_clipboard",
            "text": "test clipboard",
        },
    ))

    assert result.success is True
    assert result.output["written"] is True
    assert captured["input"] == "test clipboard"


@pytest.mark.asyncio
async def test_set_clipboard_rejected(monkeypatch):
    approval = ApprovalSystem()
    tool = WindowsClientTool(approval_system=approval)

    async def reject_request(**kwargs):
        return ApprovalDecision.REJECTED

    monkeypatch.setattr(approval, "request", reject_request)

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "set_clipboard",
            "text": "test",
        },
    ))

    assert result.success is False
    assert "not approved" in result.error.lower()


@pytest.mark.asyncio
async def test_set_clipboard_requires_approval():
    tool = WindowsClientTool()

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "set_clipboard",
            "text": "test",
        },
    ))

    assert result.success is False
    assert "ApprovalSystem" in result.error


@pytest.mark.asyncio
async def test_lock_screen_approved(monkeypatch):
    approval = ApprovalSystem()
    tool = WindowsClientTool(approval_system=approval)

    async def grant_request(**kwargs):
        return ApprovalDecision.GRANTED

    class FakeUser32:
        @staticmethod
        def LockWorkStation():
            return 1

    class FakeWindll:
        user32 = FakeUser32()

    import ctypes
    monkeypatch.setattr(ctypes, "windll", FakeWindll(), raising=False)
    monkeypatch.setattr(approval, "request", grant_request)

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={"operation": "lock_screen"},
    ))

    assert result.success is True
    assert result.output["locked"] is True


@pytest.mark.asyncio
async def test_lock_screen_rejected(monkeypatch):
    approval = ApprovalSystem()
    tool = WindowsClientTool(approval_system=approval)

    async def reject_request(**kwargs):
        return ApprovalDecision.REJECTED

    monkeypatch.setattr(approval, "request", reject_request)

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={"operation": "lock_screen"},
    ))

    assert result.success is False
    assert "not approved" in result.error.lower()


@pytest.mark.asyncio
async def test_lock_screen_requires_approval():
    tool = WindowsClientTool()

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={"operation": "lock_screen"},
    ))

    assert result.success is False
    assert "ApprovalSystem" in result.error


@pytest.mark.asyncio
async def test_get_active_window_success(monkeypatch):
    import ctypes

    class FakeUser32:
        def GetForegroundWindow(self):
            return 100

        def GetWindowTextLengthW(self, hwnd):
            return 10

        def GetWindowTextW(self, hwnd, buffer, size):
            buffer.value = "Calculator"
            return 10

        def GetWindowThreadProcessId(self, hwnd, pid):
            pid._obj.value = 1234
            return 1

    class FakeWindll:
        user32 = FakeUser32()

    class FakeProcess:
        def __init__(self, pid):
            assert pid == 1234

        def name(self):
            return "calc.exe"

    monkeypatch.setattr(ctypes, "windll", FakeWindll(), raising=False)
    monkeypatch.setattr(
        "development_manager.tools.windows_client.psutil.Process",
        FakeProcess,
    )

    result = await WindowsClientTool().run(ToolRequest(
        name="windows_client",
        arguments={"operation": "get_active_window"},
    ))

    assert result.success is True
    assert result.output["title"] == "Calculator"
    assert result.output["pid"] == 1234
    assert result.output["process_name"] == "calc.exe"


@pytest.mark.asyncio
async def test_get_active_window_not_found(monkeypatch):
    import ctypes

    class FakeUser32:
        def GetForegroundWindow(self):
            return 0

    class FakeWindll:
        user32 = FakeUser32()

    monkeypatch.setattr(ctypes, "windll", FakeWindll(), raising=False)

    result = await WindowsClientTool().run(ToolRequest(
        name="windows_client",
        arguments={"operation": "get_active_window"},
    ))

    assert result.success is False
    assert "No active window" in result.error


@pytest.mark.asyncio
async def test_get_active_window_process_unavailable(monkeypatch):
    import ctypes
    import psutil

    class FakeUser32:
        def GetForegroundWindow(self):
            return 100

        def GetWindowTextLengthW(self, hwnd):
            return 5

        def GetWindowTextW(self, hwnd, buffer, size):
            buffer.value = "Editor"
            return 6

        def GetWindowThreadProcessId(self, hwnd, pid):
            pid._obj.value = 5678
            return 1

    class FakeWindll:
        user32 = FakeUser32()

    def unavailable_process(pid):
        raise psutil.NoSuchProcess(pid)

    monkeypatch.setattr(ctypes, "windll", FakeWindll(), raising=False)
    monkeypatch.setattr(
        "development_manager.tools.windows_client.psutil.Process",
        unavailable_process,
    )

    result = await WindowsClientTool().run(ToolRequest(
        name="windows_client",
        arguments={"operation": "get_active_window"},
    ))

    assert result.success is True
    assert result.output["title"] == "Editor"
    assert result.output["pid"] == 5678
    assert result.output["process_name"] is None



@pytest.mark.asyncio
async def test_keyboard_input_requires_approval():
    result = await WindowsClientTool().run(ToolRequest(
        name="windows_client",
        arguments={"operation": "keyboard_input", "text": "Hello"},
    ))

    assert result.success is False
    assert "ApprovalSystem is required" in result.error


@pytest.mark.asyncio
async def test_keyboard_input_rejects_empty_text():
    tool = WindowsClientTool(approval_system=ApprovalSystem())

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={"operation": "keyboard_input", "text": ""},
    ))

    assert result.success is False
    assert "non-empty" in result.error


@pytest.mark.asyncio
async def test_keyboard_input_rejects_long_text():
    tool = WindowsClientTool(approval_system=ApprovalSystem())

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={"operation": "keyboard_input", "text": "A" * 1001},
    ))

    assert result.success is False
    assert "1000 characters" in result.error




@pytest.mark.asyncio
async def test_mouse_control_requires_approval():
    result = await WindowsClientTool().run(ToolRequest(
        name="windows_client",
        arguments={"operation": "mouse_control", "action": "move", "x": 100, "y": 200},
    ))

    assert result.success is False
    assert "ApprovalSystem is required" in result.error


@pytest.mark.asyncio
async def test_mouse_control_rejects_invalid_action():
    result = await WindowsClientTool().run(ToolRequest(
        name="windows_client",
        arguments={"operation": "mouse_control", "action": "drag"},
    ))

    assert result.success is False
    assert "Action must be" in result.error


@pytest.mark.asyncio
async def test_mouse_control_rejects_invalid_coordinates():
    result = await WindowsClientTool().run(ToolRequest(
        name="windows_client",
        arguments={"operation": "mouse_control", "action": "move", "x": -1, "y": 20},
    ))

    assert result.success is False
    assert "x and y" in result.error


@pytest.mark.asyncio
async def test_mouse_control_rejects_invalid_button():
    result = await WindowsClientTool().run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "mouse_control",
            "action": "click",
            "x": 10,
            "y": 20,
            "button": "extra",
        },
    ))

    assert result.success is False
    assert "Button must be" in result.error


@pytest.mark.asyncio
async def test_mouse_control_rejects_invalid_scroll_amount():
    result = await WindowsClientTool().run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "mouse_control",
            "action": "scroll",
            "amount": 100,
        },
    ))

    assert result.success is False
    assert "Scroll amount" in result.error


@pytest.mark.asyncio
async def test_mouse_control_moves_cursor(monkeypatch):
    import ctypes

    approval = ApprovalSystem()

    async def grant_request(**kwargs):
        return ApprovalDecision.GRANTED

    class FakeUser32:
        def SetCursorPos(self, x, y):
            assert (x, y) == (100, 200)
            return 1

    class FakeWindll:
        user32 = FakeUser32()

    monkeypatch.setattr(approval, "request", grant_request)
    monkeypatch.setattr(ctypes, "windll", FakeWindll(), raising=False)

    tool = WindowsClientTool(approval_system=approval)
    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "mouse_control",
            "action": "move",
            "x": 100,
            "y": 200,
        },
    ))

    assert result.success is True
    assert result.output["action"] == "move"
    assert result.output["success"] is True




@pytest.mark.asyncio
async def test_monitor_info_returns_display_details(monkeypatch):
    import sys
    import types

    fake_api = types.ModuleType("win32api")
    fake_api.EnumDisplayMonitors = lambda: [("monitor-1", None, None, None)]

    def get_monitor_info(handle):
        assert handle == "monitor-1"
        return {
            "Device": r"\\.\DISPLAY1",
            "Flags": 1,
            "Monitor": (0, 0, 1920, 1080),
            "Work": (0, 0, 1920, 1040),
        }

    fake_api.GetMonitorInfo = get_monitor_info

    fake_con = types.ModuleType("win32con")
    fake_con.MONITORINFOF_PRIMARY = 1

    monkeypatch.setitem(sys.modules, "win32api", fake_api)
    monkeypatch.setitem(sys.modules, "win32con", fake_con)

    result = await WindowsClientTool().run(
        ToolRequest(
            name="windows_client",
            arguments={"operation": "monitor_info"},
        )
    )

    assert result.success is True
    assert result.output["count"] == 1
    assert result.output["monitors"][0]["device"] == r"\\.\DISPLAY1"
    assert result.output["monitors"][0]["is_primary"] is True
    assert result.output["monitors"][0]["width"] == 1920
    assert result.output["monitors"][0]["height"] == 1080
    assert result.output["monitors"][0]["work_area"]["height"] == 1040


@pytest.mark.asyncio
async def test_monitor_info_without_monitors(monkeypatch):
    import sys
    import types

    fake_api = types.ModuleType("win32api")
    fake_api.EnumDisplayMonitors = lambda: []

    fake_con = types.ModuleType("win32con")
    fake_con.MONITORINFOF_PRIMARY = 1

    monkeypatch.setitem(sys.modules, "win32api", fake_api)
    monkeypatch.setitem(sys.modules, "win32con", fake_con)

    result = await WindowsClientTool().run(ToolRequest(
        name="windows_client",
        arguments={"operation": "monitor_info"},
    ))

    assert result.success is True
    assert result.output["count"] == 0
    assert result.output["monitors"] == []



@pytest.mark.asyncio
@pytest.mark.parametrize("action", [
    "minimize", "maximize", "restore", "close", "focus", "move", "resize",
])
async def test_window_control_operations(monkeypatch, action):
    import ctypes

    approval = ApprovalSystem()

    async def grant_request(**kwargs):
        return ApprovalDecision.GRANTED

    class FakeUser32:
        def IsWindow(self, hwnd):
            return hwnd == 123

        def ShowWindow(self, hwnd, command):
            assert hwnd == 123
            assert command in (3, 6, 9)
            return 1

        def SetForegroundWindow(self, hwnd):
            return 1

        def PostMessageW(self, hwnd, message, wparam, lparam):
            assert message == 0x0010
            return 1

        def SetWindowPos(self, hwnd, insert_after, x, y, width, height, flags):
            assert hwnd == 123
            return 1

    class FakeWindll:
        user32 = FakeUser32()

    monkeypatch.setattr(approval, "request", grant_request)
    monkeypatch.setattr(ctypes, "windll", FakeWindll(), raising=False)

    arguments = {
        "operation": "window_control",
        "action": action,
        "hwnd": 123,
    }
    if action in ("move", "resize"):
        arguments.update({"x": 100, "y": 200})
    if action == "resize":
        arguments.update({"width": 800, "height": 600})

    result = await WindowsClientTool(approval_system=approval).run(
        ToolRequest(name="windows_client", arguments=arguments)
    )

    assert result.success is True
    assert result.output["action"] == action
    assert result.output["hwnd"] == 123


@pytest.mark.asyncio
async def test_window_control_requires_approval():
    result = await WindowsClientTool().run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "window_control",
            "action": "minimize",
            "hwnd": 123,
        },
    ))

    assert result.success is False
    assert "ApprovalSystem is required" in result.error


@pytest.mark.asyncio
async def test_window_control_rejects_invalid_action():
    result = await WindowsClientTool().run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "window_control",
            "action": "invalid",
            "hwnd": 123,
        },
    ))

    assert result.success is False
    assert "Action must be" in result.error


@pytest.mark.asyncio
async def test_remote_connect_success(monkeypatch):
    import sys
    import types

    class FakeSSHClient:
        def load_system_host_keys(self):
            pass

        def set_missing_host_key_policy(self, policy):
            pass

        def connect(self, **kwargs):
            assert kwargs["hostname"] == "192.168.1.10"
            assert kwargs["username"] == "admin"

        def close(self):
            pass

    fake_paramiko = types.ModuleType("paramiko")
    fake_paramiko.SSHClient = FakeSSHClient
    fake_paramiko.RejectPolicy = type("RejectPolicy", (), {})
    monkeypatch.setitem(sys.modules, "paramiko", fake_paramiko)

    approval = ApprovalSystem()

    async def grant_request(**kwargs):
        return ApprovalDecision.GRANTED

    monkeypatch.setattr(approval, "request", grant_request)
    tool = WindowsClientTool(approval_system=approval)
    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "remote_connect",
            "host": "192.168.1.10",
            "username": "admin",
            "password": "test-password",
        },
    ))

    assert result.success is True
    assert result.output["connected"] is True
    assert result.output["host"] == "192.168.1.10"
    assert result.output["session_id"]


@pytest.mark.asyncio
async def test_remote_connect_rejected_without_connection(monkeypatch):
    import sys
    import types

    connection_attempts = []

    class FakeSSHClient:
        def load_system_host_keys(self):
            pass

        def set_missing_host_key_policy(self, policy):
            pass

        def connect(self, **kwargs):
            connection_attempts.append(kwargs)

        def close(self):
            pass

    fake_paramiko = types.ModuleType("paramiko")
    fake_paramiko.SSHClient = FakeSSHClient
    fake_paramiko.RejectPolicy = type("RejectPolicy", (), {})
    monkeypatch.setitem(sys.modules, "paramiko", fake_paramiko)

    approval = ApprovalSystem()

    async def reject_request(**kwargs):
        return ApprovalDecision.REJECTED

    monkeypatch.setattr(approval, "request", reject_request)
    tool = WindowsClientTool(approval_system=approval)

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "remote_connect",
            "host": "192.168.1.10",
            "username": "admin",
            "password": "test-password",
        },
    ))

    assert result.success is False
    assert "not approved" in result.error
    assert connection_attempts == []


@pytest.mark.asyncio
async def test_remote_connect_rejects_missing_credentials():
    result = await WindowsClientTool().run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "remote_connect",
            "host": "192.168.1.10",
            "username": "admin",
        },
    ))

    assert result.success is False
    assert "password or key_filename" in result.error


@pytest.mark.asyncio
async def test_remote_system_info_success(monkeypatch):
    tool = WindowsClientTool()
    tool._ssh_clients["test-session"] = object()

    def fake_exec(client, command, timeout):
        assert command == "hostname; whoami;"
        return {
            "stdout": "server\nadmin",
            "stderr": "",
            "exit_code": 0,
        }

    monkeypatch.setattr(tool, "_remote_exec_sync", fake_exec)

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "remote_system_info",
            "session_id": "test-session",
        },
    ))

    assert result.success is True
    assert result.output["stdout"] == "server\nadmin"


@pytest.mark.asyncio
async def test_remote_execute_approved(monkeypatch):
    approval = ApprovalSystem()
    tool = WindowsClientTool(approval_system=approval)
    tool._ssh_clients["test-session"] = object()

    async def grant_request(**kwargs):
        return ApprovalDecision.GRANTED

    def fake_exec(client, command, timeout):
        assert command == "uptime"
        return {"stdout": "up 10 days", "stderr": "", "exit_code": 0}

    monkeypatch.setattr(approval, "request", grant_request)
    monkeypatch.setattr(tool, "_remote_exec_sync", fake_exec)

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "remote_execute",
            "session_id": "test-session",
            "command": "uptime",
        },
    ))

    assert result.success is True
    assert result.output["exit_code"] == 0


@pytest.mark.asyncio
async def test_remote_execute_rejected(monkeypatch):
    approval = ApprovalSystem()
    tool = WindowsClientTool(approval_system=approval)
    tool._ssh_clients["test-session"] = object()

    async def reject_request(**kwargs):
        return ApprovalDecision.REJECTED

    monkeypatch.setattr(approval, "request", reject_request)

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "remote_execute",
            "session_id": "test-session",
            "command": "reboot",
        },
    ))

    assert result.success is False
    assert "not approved" in result.error.lower()


@pytest.mark.asyncio
async def test_remote_disconnect_success(monkeypatch):
    tool = WindowsClientTool()

    class FakeSSHClient:
        closed = False

        def close(self):
            self.closed = True

    client = FakeSSHClient()
    tool._ssh_clients["test-session"] = client

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "remote_disconnect",
            "session_id": "test-session",
        },
    ))

    assert result.success is True
    assert result.output["disconnected"] is True
    assert client.closed is True
    assert "test-session" not in tool._ssh_clients

@pytest.mark.asyncio
async def test_remote_connect_success(monkeypatch):
    import sys
    import types

    class FakeSSHClient:
        def load_system_host_keys(self):
            pass

        def set_missing_host_key_policy(self, policy):
            pass

        def connect(self, **kwargs):
            assert kwargs["hostname"] == "192.168.1.10"
            assert kwargs["username"] == "admin"

        def close(self):
            pass

    fake_paramiko = types.ModuleType("paramiko")
    fake_paramiko.SSHClient = FakeSSHClient
    fake_paramiko.RejectPolicy = type("RejectPolicy", (), {})
    monkeypatch.setitem(sys.modules, "paramiko", fake_paramiko)

    approval = ApprovalSystem()

    async def grant_request(**kwargs):
        return ApprovalDecision.GRANTED

    monkeypatch.setattr(approval, "request", grant_request)
    tool = WindowsClientTool(approval_system=approval)
    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "remote_connect",
            "host": "192.168.1.10",
            "username": "admin",
            "password": "test-password",
        },
    ))

    assert result.success is True
    assert result.output["connected"] is True
    assert result.output["host"] == "192.168.1.10"
    assert result.output["session_id"]


@pytest.mark.asyncio
async def test_remote_connect_rejects_missing_credentials():
    result = await WindowsClientTool().run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "remote_connect",
            "host": "192.168.1.10",
            "username": "admin",
        },
    ))

    assert result.success is False
    assert "password or key_filename" in result.error


@pytest.mark.asyncio
async def test_remote_system_info_success(monkeypatch):
    tool = WindowsClientTool()
    tool._ssh_clients["test-session"] = object()

    def fake_exec(client, command, timeout):
        assert command == "hostname; whoami;"
        return {
            "stdout": "server\nadmin",
            "stderr": "",
            "exit_code": 0,
        }

    monkeypatch.setattr(tool, "_remote_exec_sync", fake_exec)

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "remote_system_info",
            "session_id": "test-session",
        },
    ))

    assert result.success is True
    assert result.output["stdout"] == "server\nadmin"


@pytest.mark.asyncio
async def test_remote_execute_approved(monkeypatch):
    approval = ApprovalSystem()
    tool = WindowsClientTool(approval_system=approval)
    tool._ssh_clients["test-session"] = object()

    async def grant_request(**kwargs):
        return ApprovalDecision.GRANTED

    def fake_exec(client, command, timeout):
        assert command == "uptime"
        return {"stdout": "up 10 days", "stderr": "", "exit_code": 0}

    monkeypatch.setattr(approval, "request", grant_request)
    monkeypatch.setattr(tool, "_remote_exec_sync", fake_exec)

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "remote_execute",
            "session_id": "test-session",
            "command": "uptime",
        },
    ))

    assert result.success is True
    assert result.output["exit_code"] == 0


@pytest.mark.asyncio
async def test_remote_execute_rejected(monkeypatch):
    approval = ApprovalSystem()
    tool = WindowsClientTool(approval_system=approval)
    tool._ssh_clients["test-session"] = object()

    async def reject_request(**kwargs):
        return ApprovalDecision.REJECTED

    monkeypatch.setattr(approval, "request", reject_request)

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "remote_execute",
            "session_id": "test-session",
            "command": "reboot",
        },
    ))

    assert result.success is False
    assert "not approved" in result.error.lower()


@pytest.mark.asyncio
async def test_remote_disconnect_success(monkeypatch):
    tool = WindowsClientTool()

    class FakeSSHClient:
        closed = False

        def close(self):
            self.closed = True

    client = FakeSSHClient()
    tool._ssh_clients["test-session"] = client

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "remote_disconnect",
            "session_id": "test-session",
        },
    ))

    assert result.success is True
    assert result.output["disconnected"] is True
    assert client.closed is True
    assert "test-session" not in tool._ssh_clients

@pytest.mark.asyncio
async def test_remote_connect_rejects_invalid_port():
    result = await WindowsClientTool().run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "remote_connect",
            "host": "192.168.1.10",
            "username": "admin",
            "password": "test",
            "port": 70000,
        },
    ))

    assert result.success is False
    assert "port" in result.error.lower()


@pytest.mark.asyncio
async def test_remote_system_info_missing_session():
    result = await WindowsClientTool().run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "remote_system_info",
            "session_id": "missing-session",
        },
    ))

    assert result.success is False
    assert "session not found" in result.error.lower()


@pytest.mark.asyncio
async def test_remote_execute_missing_session():
    tool = WindowsClientTool(approval_system=ApprovalSystem())

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "remote_execute",
            "session_id": "missing-session",
            "command": "uptime",
        },
    ))

    assert result.success is False
    assert "session not found" in result.error.lower()


@pytest.mark.asyncio
async def test_remote_execute_rejects_empty_command():
    tool = WindowsClientTool(approval_system=ApprovalSystem())
    tool._ssh_clients["test-session"] = object()

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "remote_execute",
            "session_id": "test-session",
            "command": "   ",
        },
    ))

    assert result.success is False
    assert "command" in result.error.lower()


@pytest.mark.asyncio
async def test_remote_execute_requires_approval():
    tool = WindowsClientTool()
    tool._ssh_clients["test-session"] = object()

    result = await tool.run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "remote_execute",
            "session_id": "test-session",
            "command": "uptime",
        },
    ))

    assert result.success is False
    assert "ApprovalSystem" in result.error


@pytest.mark.asyncio
async def test_remote_disconnect_missing_session():
    result = await WindowsClientTool().run(ToolRequest(
        name="windows_client",
        arguments={
            "operation": "remote_disconnect",
            "session_id": "missing-session",
        },
    ))

    assert result.success is False
    assert "session not found" in result.error.lower()

from development_manager.security.path_policy import FileAccessPolicy


async def run_secure_listing(tool, path):
    return await tool.run(
        ToolRequest(
            name="windows_client",
            arguments={
                "operation": "list_directory",
                "path": str(path),
            },
        )
    )


async def test_secure_listing_workspace(tmp_path):
    (tmp_path / "test.txt").write_text("test", encoding="utf-8")

    tool = WindowsClientTool(
        policy=FileAccessPolicy(tmp_path)
    )

    result = await run_secure_listing(tool, ".")

    assert result.success is True
    assert result.output["count"] == 1


async def test_secure_listing_external_directory(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()

    external = tmp_path / "external"
    external.mkdir()

    tool = WindowsClientTool(
        policy=FileAccessPolicy(root)
    )

    result = await run_secure_listing(tool, external)

    assert result.success is False


async def test_secure_listing_hides_sensitive_entries(tmp_path):
    for name in (
        ".env",
        "keys.sqlite3",
        "private.pem",
        "application.log",
        "public.txt",
    ):
        (tmp_path / name).write_text("test", encoding="utf-8")

    (tmp_path / ".git").mkdir()
    (tmp_path / "logs").mkdir()

    tool = WindowsClientTool(
        policy=FileAccessPolicy(tmp_path)
    )

    result = await run_secure_listing(tool, ".")

    assert result.success is True

    names = {
        item["name"] for item in result.output["entries"]
    }

    assert names == {"public.txt"}


async def test_secure_listing_rejects_protected_directory(tmp_path):
    (tmp_path / ".git").mkdir()

    tool = WindowsClientTool(
        policy=FileAccessPolicy(tmp_path)
    )

    result = await run_secure_listing(tool, ".git")

    assert result.success is False


async def test_secure_listing_entry_limit(tmp_path):
    for index in range(3):
        (tmp_path / f"{index}.txt").touch()

    tool = WindowsClientTool(
        policy=FileAccessPolicy(tmp_path),
        max_directory_entries=2,
    )

    result = await run_secure_listing(tool, ".")

    assert result.success is False
    assert "limit" in result.error.lower()


async def test_secure_listing_entry_boundary(tmp_path):
    for index in range(2):
        (tmp_path / f"{index}.txt").touch()

    tool = WindowsClientTool(
        policy=FileAccessPolicy(tmp_path),
        max_directory_entries=2,
    )

    result = await run_secure_listing(tool, ".")

    assert result.success is True
    assert result.output["count"] == 2


async def test_secure_listing_frozen_workspace(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir()

    external = tmp_path / "external"
    external.mkdir()

    (root / "inside.txt").touch()
    (external / "outside.txt").touch()

    monkeypatch.chdir(root)
    tool = WindowsClientTool()

    monkeypatch.chdir(external)

    result = await run_secure_listing(tool, ".")

    assert result.success is True
    assert result.output["entries"][0]["name"] == "inside.txt"


@pytest.mark.parametrize("limit", [0, -1, True])
def test_secure_listing_invalid_limit(limit):
    with pytest.raises(ValueError):
        WindowsClientTool(max_directory_entries=limit)



def make_screenshot_security_tool(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)

    approval = ApprovalSystem()
    calls = []

    async def grant_request(**kwargs):
        calls.append("approval")
        return ApprovalDecision.GRANTED

    class FakeImage:
        width = 1920
        height = 1080

        def save(self, destination, **kwargs):
            if hasattr(destination, "write"):
                destination.write(b"fake-image")
            else:
                Path(destination).write_bytes(b"fake-image")

    def capture():
        calls.append("capture")
        return FakeImage()

    monkeypatch.setattr(approval, "request", grant_request)

    monkeypatch.setattr(
        "development_manager.tools.windows_client.ImageGrab.grab",
        capture,
    )

    tool = WindowsClientTool(approval_system=approval)

    return tool, calls


async def run_secure_screenshot(tool, filename):
    return await tool.run(
        ToolRequest(
            name="windows_client",
            arguments={
                "operation": "take_screenshot",
                "filename": filename,
            },
        )
    )


@pytest.mark.parametrize(
    "filename",
    [
        "../escape.png",
        "nested/image.png",
        ".env",
        "image.exe",
        "image.jpg",
        "CON.png",
        "image.png:secret",
        "image.png ",
        "C:relative.png",
    ],
)
async def test_secure_screenshot_invalid_filename(
    monkeypatch, tmp_path, filename
):
    tool, calls = make_screenshot_security_tool(
        monkeypatch, tmp_path
    )

    result = await run_secure_screenshot(tool, filename)

    assert result.success is False
    assert calls == []


async def test_secure_screenshot_no_overwrite(
    monkeypatch, tmp_path
):
    tool, calls = make_screenshot_security_tool(
        monkeypatch, tmp_path
    )

    folder = (
        tmp_path / "development_manager"
        / "storage" / "screenshots"
    )
    folder.mkdir(parents=True)

    target = folder / "existing.png"
    target.write_bytes(b"original")

    result = await run_secure_screenshot(tool, "existing.png")

    assert result.success is False
    assert target.read_bytes() == b"original"
    assert calls == []


async def test_secure_screenshot_frozen_workspace(
    monkeypatch, tmp_path
):
    root = tmp_path / "workspace"
    root.mkdir()

    external = tmp_path / "external"
    external.mkdir()

    tool, calls = make_screenshot_security_tool(
        monkeypatch, root
    )

    monkeypatch.chdir(external)

    result = await run_secure_screenshot(tool, "image.png")

    assert result.success is True

    expected = (
        root / "development_manager"
        / "storage" / "screenshots" / "image.png"
    )

    assert Path(result.output["path"]) == expected
    assert expected.is_file()
    assert calls == ["approval", "capture"]


async def test_secure_screenshot_valid_png(
    monkeypatch, tmp_path
):
    tool, calls = make_screenshot_security_tool(
        monkeypatch, tmp_path
    )

    result = await run_secure_screenshot(tool, "valid.png")

    assert result.success is True
    assert Path(result.output["path"]).is_file()
    assert calls == ["approval", "capture"]
