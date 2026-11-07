#!/usr/bin/env python3
"""Compare a quiet tracker snapshot with a saved Universal Tracker --list set."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import tempfile
from collections.abc import Collection, Iterable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, TextIO

if TYPE_CHECKING:
    from multiverse_tracker.engine.logic import LogicEngine
    from multiverse_tracker.session.client import SessionClient
    from multiverse_tracker.session.protocol import SnapshotMsg


def parse_ut_output(text: str, format: str = "both") -> set[str]:
    text = re.sub(r"\x1b\[[0-9;]*m", "", text).lstrip("\ufeff").strip()
    if text.startswith("["):
        try:
            value = json.loads(text)
            if isinstance(value, list) and all(isinstance(s, str) for s in value):
                return set(value)
        except ValueError:
            pass
    result = set()
    for line in text.splitlines():
        line = line.strip()
        if not line or "In logic locations :" in line:
            continue
        if format == "both" and " | " not in line:
            continue
        # UT logs each location at ERROR; support a conventional logger prefix.
        line = re.sub(r"^(?:ERROR:(?:[^:|]+:)?|\[[^\]]+\]\s*\[ERROR\]\s*:?)\s*", "", line)
        result.add(line)
    return result


def our_names(entries: Iterable[dict[str, Any]], format: str = "both", exclude_glitched: bool = False) -> set[str]:
    """Our equivalent of upstream's --list, which prints every group except unconnected."""
    rows = [
        row for row in entries if row["group"] != "unconnected" and not (exclude_glitched and row["group"].endswith("glitched"))
    ]
    return {row["name"] if format == "location" else row["region"] + " | " + row["name"] for row in rows}


def compare(ours: Collection[str], upstream: Collection[str], stream: TextIO | None = None) -> int:
    stream = stream or sys.stdout
    only_ours, only_ut = set(ours) - set(upstream), set(upstream) - set(ours)
    if not only_ours and not only_ut:
        print(f"Match: {len(ours)} locations", file=stream)
        return 0
    print("Only ours:", file=stream)
    for name in sorted(only_ours):
        print("  " + name, file=stream)
    print("Only UT:", file=stream)
    for name in sorted(only_ut):
        print("  " + name, file=stream)
    return 1


async def collect(args: argparse.Namespace) -> SnapshotMsg:
    from multiverse_tracker.session import protocol as p
    from multiverse_tracker.session.runner import LogicRunner

    queue: asyncio.Queue[p.Message] = asyncio.Queue()
    client: SessionClient | None = None

    async def update() -> None:
        if client:
            await client.update()

    worker = LogicRunner(update, on_error=lambda error: queue.put_nowait(p.Problem("logic", str(error))))
    try:

        def bootstrap() -> tuple[type[SessionClient], LogicEngine]:
            from multiverse_tracker.ap.bootstrap import (
                activate,
                ensure_archipelago,
                sync_worlds,
            )
            from multiverse_tracker.engine.logic import LogicEngine
            from multiverse_tracker.paths import data_dir
            from multiverse_tracker.settings import load

            data = data_dir()
            config = load(data / "settings.json")
            sync_worlds([Path(path) for path in config.worlds_dirs], data)
            activate(ensure_archipelago(data), data)
            from multiverse_tracker.session.client import SessionClient

            return SessionClient, LogicEngine(args.ours_yamls)

        cls, engine = await worker.run(bootstrap)
        client = cls(engine, queue.put_nowait, worker)
        from multiverse_tracker.session.seed_store import SeedStore

        with tempfile.TemporaryDirectory(prefix="mvt-parity-") as directory:
            client.seed_store = SeedStore(Path(directory) / "empty.json")  # no manual/ignored contamination
            await client.connect_to(args.address, args.name, os.environ.get("MVT_ROOM_PASSWORD", ""))
            latest = None
            latest_at = 0
            async with asyncio.timeout(args.timeout):
                while True:
                    delay = latest_at + 0.5 - asyncio.get_running_loop().time() if latest else args.timeout
                    if latest and delay <= 0:
                        return latest
                    try:
                        message = await asyncio.wait_for(queue.get(), delay)
                    except TimeoutError:
                        if latest:
                            return latest
                        raise
                    if isinstance(message, p.SnapshotMsg):
                        latest, latest_at = message, asyncio.get_running_loop().time()
                    elif isinstance(message, p.Problem):
                        # A valid protocol message reports an operational failure, not a bad argument type.
                        raise RuntimeError(message.message)  # noqa: TRY004
                    elif isinstance(message, p.PasswordRequired):
                        # A password challenge is a valid response, not a bad argument type.
                        raise RuntimeError(  # noqa: TRY004
                            "Set MVT_ROOM_PASSWORD for this password-protected room."
                        )
                    elif isinstance(message, p.Status) and message.state == "disconnected":
                        latest = None
    finally:
        if client:
            await client.shutdown()
        await worker.close()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ours-yamls", type=Path, required=True)
    parser.add_argument("--ut-output", type=Path, required=True)
    parser.add_argument("--address", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--format", choices=["both", "location"], default="both")
    parser.add_argument(
        "--exclude-glitched",
        action="store_true",
        help="use when UT's enable_glitched_logic setting was off for the saved output",
    )
    parser.add_argument("--timeout", type=float, default=60)
    args = parser.parse_args(argv)
    from multiverse_tracker.session.protocol import open_pipe

    _, output = open_pipe()  # keep generation prints out of the comparison output
    try:
        upstream = parse_ut_output(args.ut_output.read_text(encoding="utf-8"), args.format)
        snapshot = asyncio.run(collect(args))
        ours = our_names(snapshot.entries, args.format, args.exclude_glitched)
        print("Our in-logic locations:", file=output)
        for name in sorted(ours):
            print(name, file=output)
        return compare(ours, upstream, output)
    except Exception as error:  # noqa: BLE001 — CLI boundary; report arbitrary world failures with exit code 2.
        print(f"Parity check failed: {error}", file=output)
        return 2
    finally:
        output.close()


if __name__ == "__main__":
    raise SystemExit(main())
