"""Private desktop worker. Not a standalone/headless bot entry point."""

import argparse
import asyncio
import threading
from collections.abc import Coroutine, Sequence
from typing import Any, TextIO

from multiverse_tracker.bot.policy import HintPass
from multiverse_tracker.bot.runner import BotRunner
from multiverse_tracker.session import protocol as p


async def run_ipc(reader: TextIO, writer: TextIO) -> None:
    loop = asyncio.get_running_loop()
    incoming: asyncio.Queue[str | None] = asyncio.Queue()
    outgoing: asyncio.Queue[p.Message | None] = asyncio.Queue()
    runner: BotRunner | None = None
    tasks: set[asyncio.Task[Any]] = set()

    def emit(event: p.Message) -> None:
        outgoing.put_nowait(event)

    def read() -> None:
        try:
            for line in reader:
                loop.call_soon_threadsafe(incoming.put_nowait, line)
        except (OSError, UnicodeError, ValueError):
            if not loop.is_closed():
                loop.call_soon_threadsafe(incoming.put_nowait, "")
        finally:
            if not loop.is_closed():
                loop.call_soon_threadsafe(incoming.put_nowait, None)

    async def write() -> None:
        while (event := await outgoing.get()) is not None:
            await asyncio.to_thread(writer.write, event.to_json() + "\n")
            await asyncio.to_thread(writer.flush)

    def spawn(coroutine: Coroutine) -> None:
        task = asyncio.create_task(coroutine)
        tasks.add(task)

        def done(value):
            tasks.discard(value)
            if not value.cancelled() and value.exception():
                emit(p.BotLog("Bot action failed; check connection and slot."))

        task.add_done_callback(done)

    threading.Thread(target=read, daemon=True, name="bot stdin").start()
    output = asyncio.create_task(write())
    try:
        emit(p.BotStatus(False, "Bot ready"))
        while True:
            line_task = asyncio.create_task(incoming.get())
            done, _ = await asyncio.wait([line_task, output], return_when=asyncio.FIRST_COMPLETED)
            if output in done:
                line_task.cancel()
                await asyncio.gather(line_task, return_exceptions=True)
                await output
                break
            line = line_task.result()
            if line is None:
                break
            try:
                msg = p.Message.from_json(line)
                if isinstance(msg, p.Shutdown):
                    break
                if isinstance(msg, p.BotStart):
                    if runner is not None:
                        await runner.stop()
                    runner = BotRunner(
                        msg.address,
                        msg.password,
                        msg.players_dir,
                        msg.admin_slot,
                        on_event=emit,
                        room_password=msg.room_password,
                    )
                    spawn(runner.start())
                elif isinstance(msg, p.BotStop):
                    if runner:
                        await runner.stop()
                elif runner is not None:
                    if isinstance(msg, p.BotAdmin):
                        spawn(runner.admin(msg.command))
                    elif isinstance(msg, p.BotRunPass):
                        request = HintPass(
                            tuple(msg.slots),
                            msg.only_stuck,
                            msg.hints_per_player,
                            msg.allowance,
                            msg.allow_unvalidated,
                            msg.include_go_mode,
                        )
                        spawn(runner.run_pass(request))
                    elif isinstance(msg, p.BotCancelPass):
                        runner.cancel_pass()
                    elif isinstance(msg, p.BotSetOptedOut):
                        spawn(runner.set_opted_out(msg.slot, msg.value))
                    elif isinstance(msg, p.BotAcknowledgePending):
                        spawn(runner.acknowledge_pending(msg.slot))
                    else:
                        emit(p.BotLog("Unsupported bot action"))
            except Exception:  # noqa: BLE001 — credential boundary; never echo input exceptions.
                emit(p.BotLog("Unable to process bot input; check fields and pass options."))
    finally:
        if runner:
            await runner.stop()
        for task in list(tasks):
            task.cancel()
        await asyncio.gather(*list(tasks), return_exceptions=True)
        outgoing.put_nowait(None)
        try:
            await output
        except (BrokenPipeError, ConnectionResetError):
            pass


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Private Multiverse Tracker bot worker; use the desktop Bot tab.")
    parser.add_argument("--ipc", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if not args.ipc:
        parser.error("Standalone bot mode was removed. Open View → Bot tab in multiverse-tracker.")
    reader, writer = p.open_pipe()
    try:
        asyncio.run(run_ipc(reader, writer))
        return 0
    finally:
        writer.close()


if __name__ == "__main__":
    raise SystemExit(main())
