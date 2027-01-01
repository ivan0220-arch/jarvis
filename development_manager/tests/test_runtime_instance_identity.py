import asyncio
import re

from development_manager.execution.managed_process import (
    PythonProcessBackend,
)


PROGRAM = """
import os
from pathlib import Path

Path("identity.txt").write_text(
    os.environ["JARVIS_RUNTIME_INSTANCE_ID"],
    encoding="ascii",
)
"""


async def launch(tmp_path):
    backend = PythonProcessBackend(
        ("-c", PROGRAM),
        tmp_path,
    )

    child = await backend.start()

    try:
        result = await asyncio.wait_for(
            child.wait(), timeout=10
        )
        assert result.exit_code == 0

        identity = (tmp_path / "identity.txt").read_text(
            encoding="ascii"
        )

        return child, identity

    finally:
        if child.running:
            await child.stop()


async def test_instance_identity_format(tmp_path):
    child, identity = await launch(tmp_path)

    assert re.fullmatch(r"[a-f0-9]{32}", child.instance_id)
    assert identity == child.instance_id


async def test_identity_changes_on_restart(tmp_path):
    first, first_id = await launch(tmp_path)
    second, second_id = await launch(tmp_path)

    assert first_id == first.instance_id
    assert second_id == second.instance_id
    assert first_id != second_id


async def test_parent_identity_not_inherited(
    tmp_path, monkeypatch
):
    monkeypatch.setenv(
        "JARVIS_RUNTIME_INSTANCE_ID",
        "a" * 32,
    )

    child, identity = await launch(tmp_path)

    assert identity == child.instance_id
    assert identity != "a" * 32


async def test_identity_preserved_after_exit(tmp_path):
    child, identity = await launch(tmp_path)

    assert not child.running

    await child.wait()

    assert child.instance_id == identity
