"""Pure state machine. Clock, counts and eligibility are inputs, not services."""

import math
from dataclasses import dataclass, field, fields
from enum import StrEnum

from multiverse_tracker.bot.settings import DEFAULTS


class BkState(StrEnum):
    armed = "armed"
    stuck = "stuck"
    grant = "grant"
    cooldown = "cooldown"


@dataclass
class SlotRecord:
    state: BkState = BkState.armed
    stuck_seconds: float = 0
    hints_used: int = 0
    last_grant_at: float = 0
    retry_after: float = 0
    peak_since_grant: int = 0
    checks_at_grant: int = 0
    last_tick: float | None = None
    opted_out: bool = False
    paused: bool = False
    was_eligible: bool = False
    # Durable in-flight identity allows reconciliation after a process crash.
    pending_item: int | None = None
    # [finding_player, location] of hints for that item that existed before sending, so they aren't mistaken for it.
    pending_seen: list = field(default_factory=list)

    @classmethod
    def from_dict(cls, raw):
        required = {
            "state",
            "hints_used",
            "stuck_seconds",
            "last_grant_at",
            "retry_after",
            "peak_since_grant",
            "checks_at_grant",
            "last_tick",
            "opted_out",
            "paused",
        }
        if not isinstance(raw, dict) or not required <= raw.keys():
            raise ValueError("Incomplete policy state")
        value = cls(**{f.name: raw[f.name] for f in fields(cls) if f.name in raw})
        value.state = BkState(value.state)
        for name in ("stuck_seconds", "last_grant_at", "retry_after", "last_tick"):
            number = getattr(value, name)
            if number is not None and (
                type(number) not in (int, float)
                or not math.isfinite(number)
                or number < 0
            ):
                raise ValueError("Invalid policy time")
        for name in ("hints_used", "peak_since_grant", "checks_at_grant"):
            if type(getattr(value, name)) is not int or getattr(value, name) < 0:
                raise ValueError("Invalid count")
        for name in ("opted_out", "paused", "was_eligible"):
            if type(getattr(value, name)) is not bool:
                raise ValueError("Invalid flag")
        if value.pending_item is not None and type(value.pending_item) is not int:
            raise ValueError("Invalid item")
        if not isinstance(value.pending_seen, list) or any(
            not isinstance(pair, list)
            or len(pair) != 2
            or any(type(n) is not int for n in pair)
            for pair in value.pending_seen
        ):
            raise ValueError("Invalid pending hints")
        return value


@dataclass(frozen=True)
class Observation:
    count: int
    checks_done: int
    eligible: bool
    now: float


def step(record, obs, settings=DEFAULTS):
    elapsed = (
        max(0, obs.now - record.last_tick)
        if (record.last_tick is not None and record.was_eligible and obs.eligible)
        else 0
    )
    record.last_tick, record.was_eligible = obs.now, obs.eligible
    if record.state == BkState.cooldown:
        record.peak_since_grant = max(record.peak_since_grant, obs.count)
        progress = (
            record.peak_since_grant >= settings.rearm_at
            or obs.checks_done - record.checks_at_grant >= settings.rearm_checks
        )
        if (
            obs.now - record.last_grant_at >= settings.cooldown_minutes * 60
            and progress
        ):
            record.state = BkState.armed
            record.stuck_seconds = 0
            elapsed = 0
        else:
            return False
    if record.state == BkState.grant:
        return False
    if obs.count > settings.threshold:
        record.state = BkState.armed
        record.stuck_seconds = 0
        return False
    if (
        record.hints_used >= settings.max_hints_per_slot
        or not obs.eligible
        or record.paused
        or record.opted_out
    ):
        record.was_eligible = False
        return False
    if record.state == BkState.armed:
        record.state = BkState.stuck
        record.stuck_seconds = 0
        elapsed = 0
    record.stuck_seconds += elapsed
    if (
        obs.now >= record.retry_after
        and record.stuck_seconds >= settings.stuck_minutes * 60
    ):
        record.state = BkState.grant
        return True
    return False


def confirm_grant(record, obs):
    if record.state != BkState.grant:
        return
    record.hints_used += 1
    record.last_grant_at = obs.now
    record.peak_since_grant = obs.count
    record.checks_at_grant = obs.checks_done
    record.stuck_seconds = 0
    record.pending_item = None
    record.pending_seen = []
    record.state = BkState.cooldown


def fail_grant(record, obs, settings=DEFAULTS):
    record.state = BkState.stuck
    record.retry_after = obs.now + settings.cooldown_minutes * 60
    record.pending_item = None
    record.pending_seen = []


def force_grant(record, settings=DEFAULTS):
    if (
        record.hints_used >= settings.max_hints_per_slot
        or record.state == BkState.grant
    ):
        return False
    record.state = BkState.grant
    return True


def reset_cooldown(record, obs):
    if record.state == BkState.grant:
        return
    record.state = BkState.armed
    record.retry_after = 0
    record.stuck_seconds = 0
    record.last_tick = obs.now
    record.was_eligible = False
