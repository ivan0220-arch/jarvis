import json
import sqlite3
import subprocess
import sys

from contextlib import closing
from pathlib import Path

import pytest


PROGRAM = r"""
import asyncio
import json
import os
import sys

from pathlib import Path
from dataclasses import asdict

sys.path.insert(0, sys.argv[1])

from development_manager.execution.release_activation import (
    ReleaseActivationService,
)

from development_manager.execution.runtime_recovery import (
    RuntimeRecoveryPlan,
)

from development_manager.execution.runtime_recovery_journal import (
    RuntimeRecoveryJournal,
)

from development_manager.tests.test_release_manager import (
    make_manager, register,
)

from development_manager.tests.test_release_activation import (
    activate, prepare, second_release,
)


async def main():
    root = Path(sys.argv[2])
    mode = sys.argv[3]

    env = make_manager(root)
    env.first = await register(env)

    env.activation_db = root / "activation.sqlite3"

    env.activation = ReleaseActivationService(
        env.activation_db,
        env.manager,
        env.validator,
        required_suite_digest=env.release.service.suite_digest,
        owner_authorizer=env.authorize,
        create=True,
    )

    activate(env)

    second = await second_release(env)
    activate(env, prepare(env, second.release_id))

    plan = RuntimeRecoveryPlan(
        env.activation.prepare_rollback(
            owner_context=env.owner,
        ),
        "a" * 64,
        "b" * 64,
    )

    (root / "expected.json").write_text(
        json.dumps({
            "plan": asdict(plan),
            "digest": plan.digest,
        }),
        encoding="utf-8",
    )

    if mode == "before":
        original = ReleaseActivationService._rollback_in_transaction

        def interrupted(self, *args, **kwargs):
            original(self, *args, **kwargs)
            print("TRANSACTION OPEN", flush=True)
            os._exit(71)

        ReleaseActivationService._rollback_in_transaction = interrupted

    RuntimeRecoveryJournal(env.activation).commit(
        plan,
        plan.digest,
        owner_context=env.owner,
    )

    print("TRANSACTION COMMITTED", flush=True)
    os._exit(72)


asyncio.run(main())
"""


@pytest.mark.parametrize("mode", ["before", "after"])
def test_real_transaction_crash(tmp_path, mode):
    project = Path(__file__).resolve().parents[2]

    result = subprocess.run(
        [
            sys.executable,
            "-I", "-B", "-c",
            PROGRAM,
            str(project),
            str(tmp_path),
            mode,
        ],
        cwd=project,
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert result.returncode == (
        71 if mode == "before" else 72
    ), result.stdout + result.stderr

    expected = json.loads(
        (tmp_path / "expected.json").read_text(
            encoding="utf-8"
        )
    )

    baseline = expected["plan"]["rollback"]["baseline"]

    db = tmp_path / "activation.sqlite3"

    assert db.is_file()

    with closing(sqlite3.connect(
        db.as_uri() + "?mode=rw",
        uri=True,
    )) as conn:

        assert conn.execute(
            "PRAGMA integrity_check"
        ).fetchone() == ("ok",)

        state = conn.execute("""
            SELECT active_release_id,
                   previous_release_id,
                   generation
            FROM activation_state
            WHERE id = 1
        """).fetchone()

        if mode == "before":
            assert state == (
                baseline["active_release_id"],
                baseline["previous_release_id"],
                baseline["generation"],
            )

            for table in (
                "runtime_recovery_commits",
                "release_rollback_history",
            ):
                assert conn.execute("""
                    SELECT name FROM sqlite_master
                    WHERE type = 'table' AND name = ?
                """, (table,)).fetchone() is None

            print("UNCOMMITTED TRANSACTION RECOVERED")

        else:
            assert state == (
                baseline["previous_release_id"],
                None,
                baseline["generation"] + 1,
            )

            records = conn.execute("""
                SELECT plan_digest, plan_json, rollback_id
                FROM runtime_recovery_commits
            """).fetchall()

            assert len(records) == 1

            digest, plan_json, rollback_id = records[0]

            assert digest == expected["digest"]
            assert json.loads(plan_json) == expected["plan"]

            assert conn.execute("""
                SELECT restored_release_id, generation
                FROM release_rollback_history
                WHERE rollback_id = ?
            """, (rollback_id,)).fetchone() == (
                baseline["previous_release_id"],
                baseline["generation"] + 1,
            )

            print("COMMITTED TRANSACTION PRESERVED")

    print("DATABASE INTEGRITY OK")
    print("REAL CRASH RECOVERY OK")
