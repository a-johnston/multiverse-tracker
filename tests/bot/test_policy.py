from dataclasses import asdict

from multiverse_tracker.bot.policy import (
    BkState,
    Observation,
    SlotRecord,
    confirm_grant,
    fail_grant,
    force_grant,
    reset_cooldown,
    step,
)
from multiverse_tracker.bot.settings import DEFAULTS, BkSettings


def obs(count=0, checks=0, eligible=True, at=0):
    return Observation(count, checks, eligible, at * 60)


def granted():
    r = SlotRecord()
    step(r, obs(at=0), DEFAULTS)
    assert step(r, obs(at=10), DEFAULTS)
    confirm_grant(r, obs(at=10))
    return r


def test_grant_timer_and_recovery():
    r = SlotRecord()
    assert not step(r, obs(), DEFAULTS)
    assert r.state == BkState.stuck
    assert not step(r, obs(at=9), DEFAULTS)
    assert step(r, obs(at=10), DEFAULTS)
    confirm_grant(r, obs(at=10))
    assert r.hints_used == 1
    assert not step(r, obs(5, at=15), DEFAULTS)
    step(r, obs(at=41), DEFAULTS)
    assert r.state == BkState.stuck


def test_ineligible_intervals_not_credited():
    r = SlotRecord()
    step(r, obs(), DEFAULTS)
    step(r, obs(eligible=False, at=60), DEFAULTS)
    assert not step(r, obs(at=61), DEFAULTS) and r.stuck_seconds == 0
    assert step(r, obs(at=71), DEFAULTS)


def test_zero_one_zero_never_rearms():
    r = granted()
    for minute in range(40, 400, 10):
        assert not step(r, obs(1 if minute % 20 else 0, at=minute), DEFAULTS)
    assert r.state == BkState.cooldown and r.hints_used == 1


def test_checks_rearm_cap_force_and_failed_retry():
    r = granted()
    step(r, obs(checks=5, at=41), DEFAULTS)
    assert r.state == BkState.stuck
    assert force_grant(r)
    fail_grant(r, obs(at=42), DEFAULTS)
    assert r.hints_used == 1 and not step(r, obs(at=43), DEFAULTS)
    assert step(r, obs(at=73), DEFAULTS)
    confirm_grant(r, obs(at=73))
    assert r.hints_used == 2
    r.hints_used = DEFAULTS.max_hints_per_slot
    assert not force_grant(r) and not step(r, obs(at=999), DEFAULTS)


def test_rise_resets_timer_and_record_roundtrip():
    r = SlotRecord()
    step(r, obs(), DEFAULTS)
    step(r, obs(1, at=5), DEFAULTS)
    assert r.state == BkState.armed and r.stuck_seconds == 0
    assert SlotRecord.from_dict(asdict(r)) == r
    reset_cooldown(r, obs(at=6))
    assert r.state == BkState.armed
    assert DEFAULTS.cooldown_minutes == 30 and BkSettings().threshold == 0
