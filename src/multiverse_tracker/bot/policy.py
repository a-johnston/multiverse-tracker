"""Small, AP-neutral policy for explicitly requested, bounded hint passes."""

from dataclasses import dataclass, field
from typing import Any, Self

from multiverse_tracker.ap.runtime import SlotObservation


@dataclass(frozen=True)
class HintPass:
    slots: tuple[str, ...] = ()  # empty means all included players
    only_stuck: bool = True
    hints_per_player: int = 1
    allowance: int = 10  # lifetime reserved attempts per seed/player; 0 means unlimited
    allow_unvalidated: bool = False
    include_go_mode: bool = False

    def __post_init__(self) -> None:
        if type(self.hints_per_player) is not int or not 1 <= self.hints_per_player <= 10:
            raise ValueError("Hints per player must be between 1 and 10.")
        if type(self.allowance) is not int or not 0 <= self.allowance <= 1000:
            raise ValueError("Allowance must be between 0 and 1000 (0 means unlimited).")
        if any(type(value) is not bool for value in (self.only_stuck, self.allow_unvalidated, self.include_go_mode)):
            raise ValueError("Invalid pass options.")
        if any(not isinstance(name, str) or not name for name in self.slots) or len(set(self.slots)) != len(self.slots):
            raise ValueError("Invalid recipients.")


@dataclass
class SlotRecord:
    hints_used: int = 0
    reserved: int = 0
    opted_out: bool = False
    pending_item: int | None = None
    pending_seen: list[list[int]] = field(default_factory=list)

    @classmethod
    def from_dict(cls, raw: Any) -> Self:
        if not isinstance(raw, dict) or "hints_used" not in raw or "opted_out" not in raw:
            raise ValueError("Incomplete hint history")
        pending = raw.get("pending_item")
        used = raw["hints_used"]
        # Migrate the old autonomous-policy file without resetting limits or
        # losing in-flight intent. A former pause remains an exclusion.
        value = cls(
            hints_used=used,
            reserved=raw.get("reserved", used + (pending is not None)) if type(used) is int else -1,
            opted_out=raw["opted_out"] or raw.get("paused", False),
            pending_item=pending,
            pending_seen=raw.get("pending_seen", []),
        )
        if any(type(n) is not int or n < 0 for n in (value.hints_used, value.reserved)) or value.reserved < value.hints_used:
            raise ValueError("Invalid hint counts")
        if type(raw["opted_out"]) is not bool or type(raw.get("paused", False)) is not bool:
            raise ValueError("Invalid exclusion")
        if pending is not None and type(pending) is not int:
            raise ValueError("Invalid pending item")
        if not isinstance(value.pending_seen, list) or any(
            not isinstance(pair, list) or len(pair) != 2 or any(type(n) is not int for n in pair) for pair in value.pending_seen
        ):
            raise ValueError("Invalid pending hint baseline")
        if pending is not None and value.reserved <= value.hints_used:
            raise ValueError("Pending hint has no reserved allowance")
        return value


def blocked(view: SlotObservation, record: SlotRecord, request: HintPass) -> str:
    if record.opted_out:
        return "Opted out"
    if not view.connected or not view.ready:
        return view.problem or "Waiting for fresh logic and server state"
    if view.race:
        return "Race mode"
    if view.disabled:
        return "World author disabled tracking"
    if view.mismatch:
        return "Location mismatch"
    if not view.verified and not request.allow_unvalidated:
        return "Unvalidated reconstruction; explicitly allow experimental logic to proceed"
    if view.goal:
        return "Goal already completed"
    if view.beaten and not request.include_go_mode:
        return "Already in go mode"
    if record.pending_item is not None:
        return "Uncertain previous delivery; reconcile or acknowledge it first"
    if request.allowance and record.reserved >= request.allowance:
        return "Per-player allowance reached"
    if request.only_stuck and view.count != 0:
        return "Player still has checks in logic"
    return ""
