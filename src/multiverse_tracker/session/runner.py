"""Serialize all world code on one worker; coalesce snapshot requests on the loop."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from typing import Any


class LogicRunner:
    def __init__(
        self,
        update: Callable[[], Awaitable[None]] | None = None,
        *,
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        self._executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="mvt-logic"
        )
        self._update = update
        self._on_error = on_error
        self._pending = False
        self._task: asyncio.Task | None = None
        self._closed = False

    async def run(self, fn: Callable, *args: Any, **kwargs: Any) -> Any:
        if self._closed:
            raise RuntimeError("Logic runner is closed")
        return await asyncio.get_running_loop().run_in_executor(
            self._executor, partial(fn, *args, **kwargs)
        )

    def request_update(self) -> None:
        if self._closed or self._update is None:
            return
        self._pending = True
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._updates(), name="logic updates")

    async def _updates(self) -> None:
        update = self._update
        if update is None:
            return
        # Give all packages from the current websocket frame a chance to arrive.
        await asyncio.sleep(0)
        while self._pending and not self._closed:
            self._pending = False
            try:
                await update()
            except Exception as exc:  # noqa: BLE001 — route arbitrary world failures to the error callback.
                if self._on_error is not None:
                    self._on_error(exc)
                else:
                    asyncio.get_running_loop().call_exception_handler(
                        {"message": "Logic update failed", "exception": exc}
                    )

    async def wait_idle(self) -> None:
        if self._task is not None:
            await self._task

    async def close(self) -> None:
        self._closed = True
        self._pending = False
        if self._task is not None:
            await self._task
        # Never block the event loop waiting for a world that's still generating.
        await asyncio.to_thread(self._executor.shutdown, wait=True, cancel_futures=True)
