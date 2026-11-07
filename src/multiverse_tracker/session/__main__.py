"""Child process: private JSON-line stdout, human/world diagnostics on stderr."""

from __future__ import annotations

import argparse
import asyncio
import importlib
import logging
import re
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any, TextIO

from multiverse_tracker.session import protocol as p
from multiverse_tracker.session.runner import LogicRunner

if TYPE_CHECKING:
    from multiverse_tracker.engine.logic import LogicEngine
    from multiverse_tracker.session.client import SessionClient


async def serve(reader: TextIO, writer: TextIO, players_dir: Path | None) -> int:
    loop = asyncio.get_running_loop()
    incoming: asyncio.Queue[str | None] = asyncio.Queue()
    outgoing: asyncio.Queue[p.Message | None] = asyncio.Queue()
    secrets: set[str] = set()

    def redact(text: str) -> str:
        for secret in sorted(secrets, key=len, reverse=True):
            text = text.replace(secret, "[redacted]")
        return text

    def emit(message: p.Message) -> None:
        # Also redacts secrets from unexpected server output. Apply before JSON
        # encoding so quoting/non-ASCII passwords cannot evade the replacement.
        def clean(value: Any) -> Any:
            if isinstance(value, str):
                return redact(value)
            if isinstance(value, list):
                return [clean(v) for v in value]
            if isinstance(value, dict):
                return {k: clean(v) for k, v in value.items()}
            return value

        from dataclasses import asdict

        safe = type(message)(**clean(asdict(message)))
        loop.call_soon_threadsafe(outgoing.put_nowait, safe)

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
            from multiverse_tracker.ap.bootstrap import (
                activate,
                ensure_archipelago,
                missing_worlds_message,
                sync_worlds,
            )
            from multiverse_tracker.engine.logic import LogicEngine
            from multiverse_tracker.paths import data_dir
            from multiverse_tracker.settings import load

            data = data_dir()
            settings = load(data / "settings.json")
            missing = sync_worlds([Path(path) for path in settings.worlds_dirs], data)
            if missing:
                emit(p.Problem("worlds", missing_worlds_message(missing)))
            activate(ensure_archipelago(data), data)
            module = importlib.import_module("multiverse_tracker.session.client")
            return module.SessionClient, LogicEngine(players_dir or settings.players_dir or data / "players")

        client_class, engine = await runner.run(bootstrap)
        client = client_class(engine, emit, runner)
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
                message = p.Message.from_json(line)
                if isinstance(message, (p.Connect, p.SubmitPassword)) and message.password:
                    secrets.add(message.password)
                elif isinstance(message, p.Input):
                    match = re.match(
                        r"\s*!admin\s+(?:login|/option\s+server_password)\s+(.+)",
                        message.text,
                        re.IGNORECASE | re.DOTALL,
                    )
                    if match:
                        secrets.add(match[1])
                await client.handle(message)
            except Exception:  # noqa: BLE001 — credential boundary; never log input exceptions.
                # Input may contain credentials. Never echo it or its exception.
                emit(
                    p.Problem(
                        "input",
                        "Unable to process session input. Check the command or connection fields.",
                    )
                )
    except (BrokenPipeError, ConnectionResetError):
        result = 1
    except Exception as exc:  # noqa: BLE001 — process boundary; emit a redacted failure before cleanup.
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
