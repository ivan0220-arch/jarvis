import argparse
import json
import sqlite3
import sys

from dataclasses import asdict
from pathlib import Path

from development_manager.execution.linux_worker_queue import (
    LinuxWorkerQueueStore,
    LinuxWorkerQueueError,
)


def main(argv=None):
    parser = argparse.ArgumentParser()

    parser.add_argument("command", choices=("status", "archive"))
    parser.add_argument(
        "--database",
        type=Path,
        default=Path("development_manager/storage/data/linux_worker/queue.sqlite3"),
    )
    parser.add_argument("--limit", type=int, default=32)

    args = parser.parse_args(argv)

    try:
        store = LinuxWorkerQueueStore(args.database)

        moved = 0

        if args.command == "archive":
            moved = len(store.archive_finished(limit=args.limit))

        print(json.dumps({
            "archived_now": moved,
            "queue": asdict(store.summary()),
            "archive": store.archive_summary(),
        }, indent=2))

        return 0

    except (LinuxWorkerQueueError, sqlite3.Error, OSError, ValueError):
        print("Worker administration failed", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
