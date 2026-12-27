import asyncio

import pytest

from development_manager.intelligence.model_queue import (
    ModelQueue,
    ModelQueueError,
    ModelQueueFull,
    ModelQueuePriority as Priority,
)


@pytest.fixture
async def make_queue():
    queues = []

    def create(**kwargs):
        queue = ModelQueue(**kwargs)
        queues.append(queue)
        return queue

    yield create

    for queue in queues:
        await queue.close(cancel_running=True)


async def wait_state(queue, *, pending=None, running=None):
    async with asyncio.timeout(2):
        while (
            (pending is not None and queue.pending_count != pending)
            or (running is not None and queue.running_count != running)
        ):
            await asyncio.sleep(0)


async def noop():
    return "OK"


async def test_basic_execution(make_queue):
    queue = make_queue()

    assert await queue.submit("model-a", noop) == "OK"
    assert queue.running_count == 0
    assert queue.pending_count == 0


async def test_priority_and_fifo(make_queue):
    queue = make_queue()
    release = asyncio.Event()
    order = []

    first = asyncio.create_task(
        queue.submit("model-a", release.wait)
    )

    await wait_state(queue, running=1)

    async def record(name):
        order.append(name)

    tasks = []

    for name, priority in [
        ("low", Priority.LOW),
        ("high-1", Priority.HIGH),
        ("high-2", Priority.HIGH),
        ("urgent", Priority.URGENT),
    ]:
        task = asyncio.create_task(queue.submit(
            "model-a",
            lambda name=name: record(name),
            priority=priority,
        ))
        tasks.append(task)
        await wait_state(queue, pending=len(tasks))

    release.set()
    await asyncio.gather(first, *tasks)

    assert order == ["urgent", "high-1", "high-2", "low"]


async def test_per_model_limit(make_queue):
    queue = make_queue(max_running=2, per_model_limit=1)
    release = asyncio.Event()

    a1 = asyncio.create_task(queue.submit("a", release.wait))
    await wait_state(queue, running=1)

    a2 = asyncio.create_task(queue.submit(
        "a", noop, priority=Priority.HIGH
    ))
    await wait_state(queue, pending=1)

    b1 = asyncio.create_task(queue.submit("b", release.wait))
    await wait_state(queue, running=2, pending=1)

    release.set()
    await asyncio.gather(a1, a2, b1)

    assert queue.running_count == 0


async def test_queue_capacity(make_queue):
    queue = make_queue(max_pending=1)
    release = asyncio.Event()

    first = asyncio.create_task(queue.submit("a", release.wait))
    await wait_state(queue, running=1)

    second = asyncio.create_task(queue.submit("b", noop))
    await wait_state(queue, pending=1)

    with pytest.raises(ModelQueueFull):
        await queue.submit("c", noop)

    release.set()
    await asyncio.gather(first, second)


async def test_cancel_pending_task(make_queue):
    queue = make_queue()
    release = asyncio.Event()
    calls = []

    async def operation():
        calls.append(True)

    first = asyncio.create_task(queue.submit("a", release.wait))
    await wait_state(queue, running=1)

    second = asyncio.create_task(queue.submit("b", operation))
    await wait_state(queue, pending=1)

    second.cancel()

    with pytest.raises(asyncio.CancelledError):
        await second

    release.set()
    await first

    assert not calls
    assert queue.pending_count == 0


async def test_cancel_running_task(make_queue):
    queue = make_queue()
    entered = asyncio.Event()
    released = asyncio.Event()

    async def operation():
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            released.set()

    task = asyncio.create_task(queue.submit("a", operation))
    await asyncio.wait_for(entered.wait(), 2)

    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    await asyncio.wait_for(released.wait(), 2)
    await wait_state(queue, running=0)


async def test_failure_does_not_block_queue(make_queue):
    queue = make_queue()
    calls = []

    async def broken():
        calls.append(True)
        raise RuntimeError("Model failed")

    with pytest.raises(RuntimeError):
        await queue.submit("a", broken)

    assert len(calls) == 1
    assert await queue.submit("a", noop) == "OK"


async def test_graceful_shutdown(make_queue):
    queue = make_queue()
    release = asyncio.Event()

    first = asyncio.create_task(queue.submit("a", release.wait))
    await wait_state(queue, running=1)

    second = asyncio.create_task(queue.submit("b", noop))
    await wait_state(queue, pending=1)

    closing = asyncio.create_task(queue.close())

    with pytest.raises(ModelQueueError):
        await second

    assert not queue.accepting
    assert not closing.done()

    with pytest.raises(ModelQueueError):
        await queue.submit("c", noop)

    release.set()
    await asyncio.gather(first, closing)

    assert queue.running_count == 0
    assert queue.pending_count == 0


async def test_forced_shutdown(make_queue):
    queue = make_queue()

    task = asyncio.create_task(queue.submit(
        "a", asyncio.Event().wait
    ))

    await wait_state(queue, running=1)
    await queue.close(cancel_running=True)

    with pytest.raises(asyncio.CancelledError):
        await task

    assert queue.running_count == 0


async def test_cancel_shutdown_preserves_running_task(make_queue):
    queue = make_queue()
    release = asyncio.Event()

    task = asyncio.create_task(queue.submit("a", release.wait))
    await wait_state(queue, running=1)

    closing = asyncio.create_task(queue.close())

    async with asyncio.timeout(2):
        while queue.accepting:
            await asyncio.sleep(0)

    closing.cancel()

    with pytest.raises(asyncio.CancelledError):
        await closing

    assert queue.running_count == 1
    assert not task.done()

    release.set()
    await task
    await queue.close()


@pytest.mark.parametrize("options", [
    {"max_running": 0},
    {"max_running": True},
    {"max_running": 1.5},
    {"max_pending": 0},
    {"per_model_limit": 0},
    {"max_running": 1, "per_model_limit": 2},
])
def test_invalid_queue_limits(options):
    with pytest.raises(ValueError):
        ModelQueue(**options)


@pytest.mark.parametrize("model_id,operation,priority", [
    ("", noop, Priority.NORMAL),
    (" model", noop, Priority.NORMAL),
    ("model", None, Priority.NORMAL),
    ("model", noop, 20),
])
async def test_invalid_submission(
    make_queue, model_id, operation, priority,
):
    queue = make_queue()

    with pytest.raises(ValueError):
        await queue.submit(
            model_id, operation, priority=priority
        )

    assert queue.running_count == 0
    assert queue.pending_count == 0
