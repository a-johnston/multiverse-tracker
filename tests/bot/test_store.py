import os

import pytest

from multiverse_tracker.bot.policy import BkState, SlotRecord
from multiverse_tracker.bot.store import AlreadyRunning, BotStateStore, StateError


def test_restart_preserves_limits_and_second_instance_refused(tmp_path):
    one = BotStateStore(tmp_path, "seed")
    one.acquire()
    try:
        one.save(0, 1, SlotRecord(hints_used=3, state=BkState.cooldown, last_tick=12))
        two = BotStateStore(tmp_path, "seed")
        with pytest.raises(AlreadyRunning):
            two.acquire()
    finally:
        one.release()
    two.acquire()
    try:
        record = two.load(0, 1)
        assert (
            record.hints_used == 3
            and record.state == BkState.cooldown
            and record.last_tick is None
        )
    finally:
        two.release()


def test_stale_lock_and_corrupt_state_fail_closed(tmp_path):
    store = BotStateStore(tmp_path, "../seed")
    tmp_path.mkdir(exist_ok=True)
    store.lock_path.write_text("999999999")
    store.acquire()
    assert store.lock_path.read_text() == str(os.getpid())
    store.release()
    store.path.write_text("{bad")
    with pytest.raises(StateError):
        store.load(0, 1)


def test_pending_hint_baseline_survives_a_restart(tmp_path):
    store = BotStateStore(tmp_path, "seed")
    store.acquire()
    store.save(0, 1, SlotRecord(pending_item=7, pending_seen=[[2, 123]]))
    assert store.load(0, 1).pending_seen == [[2, 123]]
    store.release()


def test_state_from_before_the_baseline_still_loads(tmp_path):
    from dataclasses import asdict

    raw = asdict(SlotRecord())
    del raw["pending_seen"]
    assert SlotRecord.from_dict(raw).pending_seen == []


@pytest.mark.parametrize("bad", ["x", [1], [["a", 2]], [[1]]])
def test_malformed_baseline_is_rejected(bad):
    from dataclasses import asdict

    with pytest.raises(ValueError):
        SlotRecord.from_dict({**asdict(SlotRecord()), "pending_seen": bad})
