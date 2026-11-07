import os
import pytest
from multiverse_tracker.bot.store import BotStateStore, AlreadyRunning, StateError
from multiverse_tracker.bot.policy import SlotRecord, BkState


def test_restart_preserves_limits_and_second_instance_refused(tmp_path):
    one = BotStateStore(tmp_path, 'seed'); one.acquire()
    try:
        one.save(0, 1, SlotRecord(hints_used=3, state=BkState.cooldown, last_tick=12))
        two = BotStateStore(tmp_path, 'seed')
        with pytest.raises(AlreadyRunning): two.acquire()
    finally: one.release()
    two.acquire()
    try:
        record = two.load(0, 1)
        assert record.hints_used == 3 and record.state == BkState.cooldown and record.last_tick is None
    finally: two.release()


def test_stale_lock_and_corrupt_state_fail_closed(tmp_path):
    store = BotStateStore(tmp_path, '../seed')
    tmp_path.mkdir(exist_ok=True); store.lock_path.write_text('999999999')
    store.acquire(); assert store.lock_path.read_text() == str(os.getpid()); store.release()
    store.path.write_text('{bad')
    with pytest.raises(StateError): store.load(0, 1)
