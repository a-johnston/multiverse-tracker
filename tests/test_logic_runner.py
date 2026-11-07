import asyncio
import threading
import time

import pytest

from multiverse_tracker.session.runner import LogicRunner


async def test_calls_are_serialized_on_one_worker_not_event_loop():
    runner = LogicRunner()
    active = 0
    threads = set()

    def work(value):
        nonlocal active
        active += 1
        assert active == 1
        threads.add(threading.get_ident())
        time.sleep(0.02)
        active -= 1
        return value

    try:
        tasks = [asyncio.create_task(runner.run(work, i)) for i in range(4)]
        await asyncio.sleep(0.01)
        assert not tasks[0].done()  # the loop is responsive while generation sleeps
        assert await asyncio.gather(*tasks) == list(range(4))
        assert len(threads) == 1 and threading.get_ident() not in threads
    finally:
        await runner.close()


async def test_updates_coalesce_and_request_during_update_is_not_lost():
    started = asyncio.Event()
    release = asyncio.Event()
    calls = 0

    async def update():
        nonlocal calls
        calls += 1
        started.set()
        await release.wait()

    runner = LogicRunner(update)
    try:
        for _ in range(100):
            runner.request_update()
        await started.wait()
        assert calls == 1
        for _ in range(100):
            runner.request_update()
        release.set()
        await runner.wait_idle()
        assert calls == 2
    finally:
        await runner.close()


async def test_worker_exception_does_not_poison_runner():
    runner = LogicRunner()
    try:
        with pytest.raises(ValueError, match="bad world"):
            await runner.run(lambda: (_ for _ in ()).throw(ValueError("bad world")))
        assert await runner.run(lambda: 42) == 42
    finally:
        await runner.close()


async def test_update_errors_are_reported_and_next_update_works():
    errors = []

    async def update():
        raise ValueError("bad evaluation")

    runner = LogicRunner(update, on_error=errors.append)
    try:
        runner.request_update()
        await runner.wait_idle()
        assert len(errors) == 1 and str(errors[0]) == "bad evaluation"
    finally:
        await runner.close()
