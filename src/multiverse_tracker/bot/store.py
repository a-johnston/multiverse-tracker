"""Durable per-seed policy state and a kernel-held, crash-safe local lock."""

import hashlib
import json
import os
from dataclasses import asdict
from pathlib import Path
from typing import Any, BinaryIO

from multiverse_tracker.bot.policy import SlotRecord
from multiverse_tracker.storage import atomic_json


class AlreadyRunning(Exception):
    pass


class StateError(Exception):
    pass


class BotStateStore:
    def __init__(self, dir: Path, seed: str) -> None:
        self.dir = Path(dir)
        key = hashlib.sha256(seed.encode()).hexdigest()
        self.path = self.dir / (key + ".json")
        self.lock_path = self.dir / (key + ".lock")
        self._lock: BinaryIO | None = None

    def acquire(self) -> None:
        if self._lock is not None:
            raise AlreadyRunning("This bot already owns the room lock.")
        self.dir.mkdir(parents=True, exist_ok=True)
        stream = self.lock_path.open("a+b")
        try:
            if os.name == "nt":
                import msvcrt

                if self.lock_path.stat().st_size == 0:
                    stream.write(b" ")
                    stream.flush()
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            stream.close()
            raise AlreadyRunning("Another bot is running for this seed on this machine.") from exc
        stream.seek(0)
        stream.truncate()
        stream.write(str(os.getpid()).encode())
        stream.flush()
        self._lock = stream

    def release(self) -> None:
        if self._lock:
            if os.name == "nt":
                import msvcrt

                self._lock.seek(0)
                msvcrt.locking(self._lock.fileno(), msvcrt.LK_UNLCK, 1)
            self._lock.close()
            self._lock = None
        # Keep the inode: unlinking would let two processes lock different files.
        # A dead process releases its kernel lock, so a stale PID never blocks.

    def _read(self) -> dict[str, Any]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise TypeError("Expected object")
            return raw
        except FileNotFoundError:
            return {}
        except (OSError, TypeError, ValueError) as exc:
            raise StateError("Bot state is unreadable; refusing to reset hint limits. Restore the state file.") from exc

    def load(self, team: int, slot: int) -> SlotRecord:
        raw = self._read().get(f"{team}:{slot}")
        if raw is None:
            return SlotRecord()
        try:
            record = SlotRecord.from_dict(raw)
        except (TypeError, ValueError) as exc:
            raise StateError("Invalid slot policy state; hints disabled.") from exc
        record.last_tick = None
        record.was_eligible = False  # no credit for downtime
        return record

    def save(self, team: int, slot: int, record: SlotRecord) -> None:
        raw = self._read()
        raw[f"{team}:{slot}"] = asdict(record)
        atomic_json(self.path, raw)
