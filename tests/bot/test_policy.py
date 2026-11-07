from dataclasses import asdict, replace

import pytest

from multiverse_tracker.ap.runtime import SlotObservation
from multiverse_tracker.bot.policy import HintPass, SlotRecord, blocked


def view(**kwargs):
    return replace(SlotObservation("Alice", "seed", 0, 1, 1, connected=True, ready=True, count=0, verified=True), **kwargs)


@pytest.mark.parametrize(
    "changes",
    [
        {"race": True},
        {"disabled": True},
        {"mismatch": True},
        {"ready": False},
        {"connected": False},
        {"goal": True},
        {"beaten": True},
        {"verified": False},
        {"count": 1},
    ],
)
def test_default_pass_filters_and_safeguards(changes):
    assert not blocked(view(), SlotRecord(), HintPass())
    assert blocked(view(**changes), SlotRecord(), HintPass())


def test_manual_options_relax_policy_not_safety():
    request = HintPass(only_stuck=False, include_go_mode=True, allow_unvalidated=True, allowance=0)
    assert not blocked(view(count=5, beaten=True, verified=False), SlotRecord(reserved=100), request)
    for field in ("race", "disabled", "mismatch", "goal"):
        assert blocked(view(**{field: True}), SlotRecord(), request)
    assert blocked(view(), SlotRecord(opted_out=True), request)
    assert blocked(view(), SlotRecord(reserved=1, pending_item=7), request)


@pytest.mark.parametrize(
    "options",
    [
        {"hints_per_player": 0},
        {"hints_per_player": 11},
        {"hints_per_player": True},
        {"allowance": -1},
        {"allowance": 1001},
        {"only_stuck": 1},
        {"slots": ("Alice", "Alice")},
    ],
)
def test_bounded_validated_request(options):
    with pytest.raises(ValueError):
        HintPass(**options)


def test_allowance_counts_reservations_not_only_confirmed():
    assert blocked(view(), SlotRecord(hints_used=1, reserved=2), HintPass(allowance=2))


def test_history_roundtrip_and_legacy_migration():
    record = SlotRecord(2, 3, True, 7, [[1, 123]])
    assert SlotRecord.from_dict(asdict(record)) == record
    legacy = {"hints_used": 2, "opted_out": False, "paused": True, "pending_item": 7, "pending_seen": [[1, 123]]}
    assert SlotRecord.from_dict(legacy) == record


@pytest.mark.parametrize(
    "raw",
    [
        {},
        {"hints_used": True, "opted_out": False},
        {"hints_used": 2, "reserved": 1, "opted_out": False},
        {"hints_used": 0, "opted_out": "yes"},
        {"hints_used": 0, "opted_out": False, "pending_seen": [[True, 1]]},
    ],
)
def test_bad_history_is_not_reset(raw):
    with pytest.raises(ValueError):
        SlotRecord.from_dict(raw)
