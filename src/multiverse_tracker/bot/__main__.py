"""Headless bot or a private JSON-pipe child. Never accepts passwords in argv."""

import argparse
import asyncio
import getpass
import os
import signal
import sys
import threading
from collections.abc import Coroutine, Sequence
from pathlib import Path
from typing import Any, TextIO, cast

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

    def spawn[T](coroutine: Coroutine[Any, Any, T]) -> None:
        task = asyncio.create_task(coroutine)
        tasks.add(task)

        def done(value: asyncio.Task[T]) -> None:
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
                        set(msg.opt_out),
                        on_event=emit,
                    )
                    # Keep input responsive during generation; shutdown cancels the
                    # startup task before closing its worker below.
                    spawn(runner.start())
                elif isinstance(msg, p.BotStop):
                    if runner:
                        await runner.stop()
                elif runner is not None:
                    if isinstance(msg, p.BotAdmin):
                        spawn(runner.admin(msg.command))
                    elif isinstance(msg, p.BotGrantNow):
                        spawn(runner.grant_now(msg.slot))
                    elif isinstance(msg, p.BotSetPaused):
                        runner.set_paused(msg.slot, msg.value)
                    elif isinstance(msg, p.BotSetOptedOut):
                        runner.set_opted_out(msg.slot, msg.value)
                    elif isinstance(msg, p.BotResetCooldown):
                        runner.reset_cooldown(msg.slot)
                    else:
                        emit(p.BotLog("Unsupported bot action"))
            except Exception:  # noqa: BLE001 — credential boundary; never log input exceptions.
                # A malformed BotStart/BotAdmin can contain a credential.
                emit(p.BotLog("Unable to process bot input; check fields and connection."))
    finally:
        for task in list(tasks):
            task.cancel()
        await asyncio.gather(*list(tasks), return_exceptions=True)
        if runner:
            await runner.stop()
        outgoing.put_nowait(None)
        try:
            await output
        except (BrokenPipeError, ConnectionResetError):
            pass


async def run_headless(args: argparse.Namespace, password: str, writer: TextIO) -> int:
    def say(text: str) -> None:
        writer.write(text + "\n")
        writer.flush()

    def emit(event: p.Message) -> None:
        text = (
            event.line
            if isinstance(event, p.BotLog)
            else event.message
            if isinstance(event, p.BotStatus)
            else event.text
            if isinstance(event, p.BotAdminOutput)
            else None
        )
        if text is not None:
            say(text)

    runner = BotRunner(
        args.address,
        password,
        args.players_dir,
        args.admin_slot,
        set(args.opt_out),
        on_event=emit,
        worlds_dirs=args.worlds_dir,
    )

    def interrupted() -> None:
        if runner.finished.is_set():
            os._exit(130)
        say("Stopping. A world that is generating has to finish first; interrupt again to quit now.")
        runner.finished.set()

    loop = asyncio.get_running_loop()
    signals = (signal.SIGINT, signal.SIGTERM)
    for sig in signals:
        try:
            loop.add_signal_handler(sig, interrupted)
        except (NotImplementedError, RuntimeError):
            pass
    # Generation can take minutes, so it runs beside the wait for a signal rather than before it.
    start = asyncio.create_task(runner.start())
    try:
        await runner.finished.wait()
    finally:
        await runner.stop()
        start.cancel()
        await asyncio.gather(start, return_exceptions=True)
        for sig in signals:
            try:
                loop.remove_signal_handler(sig)
            except (NotImplementedError, RuntimeError):
                pass
    return 1 if runner.failed else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Host-run BK hint bot (no Qt)")
    parser.add_argument("address", nargs="?")
    parser.add_argument("--players-dir", type=Path)
    parser.add_argument("--admin-slot")
    parser.add_argument("--opt-out", nargs="+", default=[])
    parser.add_argument(
        "--worlds-dir",
        action="append",
        metavar="DIR",
        help="Folder of apworlds, repeatable. Replaces the folders saved in the desktop settings.",
    )
    parser.add_argument("--ipc", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int | None:
    parser = build_parser()
    args = parser.parse_args(argv)
    password = None
    if not args.ipc:
        if not args.address or args.players_dir is None:
            parser.error("address and --players-dir are required")
        from multiverse_tracker.address import normalize

        try:
            args.address = normalize(args.address)
        except ValueError:
            parser.error("Invalid server address; use host:port or a valid port.")
        password = os.environ.get("MVT_ADMIN_PASSWORD")
        if not password and sys.stdin.isatty():
            password = getpass.getpass("Admin password: ")
        if not password:
            parser.error("Set MVT_ADMIN_PASSWORD or enter an admin password interactively.")
    reader, writer = p.open_pipe()
    try:
        return asyncio.run(run_ipc(reader, writer)) if args.ipc else asyncio.run(run_headless(args, cast(str, password), writer))
    except KeyboardInterrupt:
        return 0
    finally:
        writer.close()


if __name__ == "__main__":
    raise SystemExit(main())
