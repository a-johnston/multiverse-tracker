"""BK defaults: edit this one module; no environment/file configuration layer."""

from dataclasses import dataclass


@dataclass(frozen=True)
class BkSettings:
    # Eligibility / hysteresis
    threshold: int = 0
    stuck_minutes: float = 10
    cooldown_minutes: float = 30
    rearm_at: int = 3
    rearm_checks: int = 5
    max_hints_per_slot: int = 10
    count_excluded: bool = False
    # Operational timings
    tick_seconds: float = 5
    hint_confirm_seconds: float = 15
    max_candidate_attempts: int = 3


DEFAULTS = BkSettings()
