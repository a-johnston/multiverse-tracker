"""Child process: private JSON-line stdout, human/world diagnostics on stderr."""

from __future__ import annotations

import argparse
import asyncio
import importlib
import logging
import threading
from pathlib import Path
from typing import TYPE_CHECKING, TextIO

from multiverse_tracker.ap.bootstrap import UnapprovedVersion
from multiverse_tracker.ap.install import InstallError
from multiverse_tracker.session import protocol as p
from multiverse_tracker.session.runner import LogicRunner

if TYPE_CHECKING:
    from multiverse_tracker.engine.logic import LogicEngine
    from multiverse_tracker.session.client import SessionClient


async def serve(reader: TextIO, writer: TextIO, players_dir: Path | None) -> int:
    loop = asyncio.get_running_loop()
    incoming: asyncio.Queue[str | None] = asyncio.Queue()
    outgoing: asyncio.Queue[p.Message | None] = asyncio.Queue()

    def emit(message: p.Message) -> None:
        # Thread-safe: the logic worker and logging handlers emit too.
        loop.call_soon_threadsafe(outgoing.put_nowait, message)

    def read_lines() -> None:
        # A daemon reader also works on Windows anonymous pipes. Unlike
        # to_thread(readline), it can't hold asyncio's executor open on /exit.
        try:
            for line in reader:
                loop.call_soon_threadsafe(incoming.put_nowait, line)
        except (OSError, UnicodeError, ValueError):
            if not loop.is_closed():
                emit(p.Problem("input", "Unable to read UTF-8 session input."))
        finally:
            if not loop.is_closed():
                loop.call_soon_threadsafe(incoming.put_nowait, None)

    async def write_lines() -> None:
        while (message := await outgoing.get()) is not None:

            def write() -> None:
                writer.write(message.to_json() + "\n")
                writer.flush()

            await asyncio.to_thread(write)

    class ClientOutput(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            emit(p.Printed([{"text": record.getMessage()}], "client"))

    client: SessionClient | None = None

    async def update() -> None:
        if client is not None:
            await client.update()

    runner = LogicRunner(
        update,
        on_error=lambda error: emit(p.Problem("logic_error", f"Logic update failed: {error}")),
    )
    client_logger = logging.getLogger("Client")
    handler = ClientOutput()
    client_logger.addHandler(handler)
    client_logger.setLevel(logging.INFO)
    client_logger.propagate = False
    output_task = asyncio.create_task(write_lines())
    input_task = None
    exit_task = None
    threading.Thread(target=read_lines, name="session stdin", daemon=True).start()
    result = 0
    try:
        emit(p.Status("disconnected", "Preparing Archipelago"))

        def bootstrap() -> tuple[type[SessionClient], LogicEngine]:
            from multiverse_tracker.ap.bootstrap import bootstrap_engine

            engine = bootstrap_engine(players_dir)
            module = importlib.import_module("multiverse_tracker.session.client")
            return module.SessionClient, engine

        client_class, engine = await runner.run(bootstrap)
        client = client_class(engine, emit, runner)
        emit(p.RuntimeInfo(client.archipelago_version))
        exit_task = asyncio.create_task(client.exit_event.wait())
        while not client.exit_event.is_set():
            input_task = asyncio.create_task(incoming.get())
            done, _ = await asyncio.wait(
                [input_task, exit_task, output_task],
                return_when=asyncio.FIRST_COMPLETED,
            )
            if output_task in done:
                await output_task  # broken pipe, or other transport failure
                break
            if exit_task in done:
                break
            line = input_task.result()
            if line is None:
                break
            try:
                await client.handle(p.Message.from_json(line))
            except Exception:  # noqa: BLE001 — credential boundary; never log input exceptions.
                # Input may contain credentials. Never echo it or its exception.
                emit(
                    p.Problem(
                        "input",
                        "Unable to process session input. Check the command or connection fields.",
                    )
                )
    except UnapprovedVersion as exc:
        emit(p.UnapprovedVersion(exc.version, exc.sha256))
        result = 1
    except InstallError as exc:
        emit(p.Problem("archipelago_folder", str(exc)))
        result = 1
    except (BrokenPipeError, ConnectionResetError):
        result = 1
    except Exception as exc:  # noqa: BLE001 — process boundary; report the failure before cleanup.
        emit(p.Problem("session_error", f"Session failed: {type(exc).__name__}: {exc}"))
        result = 1
    finally:
        if input_task is not None and not input_task.done():
            input_task.cancel()
            await asyncio.gather(input_task, return_exceptions=True)
        if exit_task is not None:
            exit_task.cancel()
            await asyncio.gather(exit_task, return_exceptions=True)
        if client is not None:
            await client.shutdown()
        await runner.close()
        client_logger.removeHandler(handler)
        # emit() uses call_soon_threadsafe, so let its last callbacks enqueue.
        await asyncio.sleep(0)
        outgoing.put_nowait(None)
        try:
            await output_task
        except (BrokenPipeError, ConnectionResetError):
            result = 1
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Multiverse Tracker session process")
    parser.add_argument("--players-dir", type=Path)
    args = parser.parse_args()
    reader, writer = p.open_pipe()  # absolutely before AP imports
    try:
        return asyncio.run(serve(reader, writer, args.players_dir))
    finally:
        writer.close()


if __name__ == "__main__":
    raise SystemExit(main())
