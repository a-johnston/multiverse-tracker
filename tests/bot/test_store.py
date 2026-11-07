from dataclasses import asdict

import pytest

from multiverse_tracker.bot.policy import SlotRecord
from multiverse_tracker.bot.store import AlreadyRunning, BotStateStore, StateError


def test_restart_preserves_reservations_exclusions_and_lock(tmp_path):
    first = BotStateStore(tmp_path, "seed")
    first.acquire()
    record = SlotRecord(2, 3, True, 7, [[2, 123]])
    first.save(0, 1, record)
    other = BotStateStore(tmp_path, "seed")
    with pytest.raises(AlreadyRunning):
        other.acquire()
    first.release()
    other.acquire()
    assert other.load(0, 1) == record
    other.release()


def test_corrupt_history_fails_closed(tmp_path):
    store = BotStateStore(tmp_path, "seed")
    store.acquire()
    try:
        store.path.write_text("not json")
        with pytest.raises(StateError):
            store.load(0, 1)
        store.path.write_text('{"0:1": {"hints_used": -1, "opted_out": false}}')
        with pytest.raises(StateError):
            store.load(0, 1)
    finally:
        store.release()


def test_old_history_keeps_used_allowance(tmp_path):
    import json

    store = BotStateStore(tmp_path, "seed")
    store.acquire()
    try:
        legacy = asdict(SlotRecord(2, 2))
        legacy.pop("reserved")
        legacy["state"] = "cooldown"
        store.path.write_text(json.dumps({"0:1": legacy}))
        assert store.load(0, 1).reserved == 2
    finally:
        store.release()
