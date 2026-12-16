from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from development_manager.core.tool import Tool, ToolRequest, ToolResult


class TimeTool(Tool):
    """Возвращает текущее время в разных форматах.

    Аргументы (все опциональны):
    - timezone: имя таймзоны (например, "Europe/Moscow")
    - format: "iso" | "human" | "unix" (по умолчанию "iso")
    """

    name = "get_time"

    async def run(self, request: ToolRequest) -> ToolResult:
        tz_name = request.arguments.get("timezone")
        fmt = request.arguments.get("format", "iso")

        try:
            if tz_name:
                tz = ZoneInfo(tz_name)
            else:
                tz = datetime.now().astimezone().tzinfo
        except Exception as exc:
            return ToolResult(
                tool=self.name,
                success=False,
                error=f"Invalid timezone '{tz_name}': {exc}",
            )

        now = datetime.now(tz)
        utc_now = datetime.now(timezone.utc)

        output = {
            "iso": now.isoformat(),
            "unix": int(now.timestamp()),
            "human": now.strftime("%Y-%m-%d %H:%M:%S"),
            "human_ru": now.strftime("%d.%m.%Y %H:%M:%S"),
            "date": now.strftime("%Y-%m-%d"),
            "date_ru": now.strftime("%d.%m.%Y"),
            "time": now.strftime("%H:%M:%S"),
            "weekday": now.strftime("%A"),
            "weekday_ru": self._weekday_ru(now.weekday()),
            "timezone": str(now.tzinfo),
            "utc_iso": utc_now.isoformat(),
        }

        if fmt == "human":
            return ToolResult(
                tool=self.name,
                success=True,
                output=output["human_ru"],
            )
        if fmt == "unix":
            return ToolResult(
                tool=self.name,
                success=True,
                output=output["unix"],
            )

        return ToolResult(
            tool=self.name,
            success=True,
            output=output,
        )

    @staticmethod
    def _weekday_ru(weekday: int) -> str:
        days = [
            "Понедельник", "Вторник", "Среда",
            "Четверг", "Пятница", "Суббота", "Воскресенье",
        ]
        return days[weekday]