from development_manager.core.tool import ToolRequest


async def test_time_iso_format(tools):
    result = await tools.get("get_time").run(
        ToolRequest(name="get_time", arguments={})
    )
    assert result.success is True
    assert "iso" in result.output
    assert "unix" in result.output
    assert result.output["unix"] > 0


async def test_time_human_format(tools):
    result = await tools.get("get_time").run(
        ToolRequest(name="get_time", arguments={"format": "human"})
    )
    assert result.success is True
    assert len(result.output) == 19  # "DD.MM.YYYY HH:MM:SS"


async def test_time_timezone(tools):
    result = await tools.get("get_time").run(
        ToolRequest(
            name="get_time",
            arguments={"timezone": "Europe/Moscow"},
        )
    )
    assert result.success is True
    assert (
        "Moscow" in result.output["timezone"]
        or "+03" in result.output["iso"]
    )


async def test_time_invalid_timezone(tools):
    result = await tools.get("get_time").run(
        ToolRequest(
            name="get_time",
            arguments={"timezone": "Mars/Olympus"},
        )
    )
    assert result.success is False
    assert "Invalid timezone" in result.error