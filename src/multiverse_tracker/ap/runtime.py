"""AP-neutral runtime contract. Importing this module never loads Archipelago or Qt.

The stock implementation lives in an isolated worker process. Applications own
policy; the runtime owns AP objects, reconstruction, subscriptions and delivery.
Other backends can implement BotRuntime without emulating CommonContext.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class Hint:
    item: int
    finder: int
    location: int
    receiver: int
    found: bool = False


@dataclass(frozen=True)
class SlotObservation:
    name: str
    seed: str
    team: int
    number: int
    revision: int
    connected: bool = False
    ready: bool = False
    count: int | None = None
    goal: bool = False
    beaten: bool = False
    race: bool = False
    disabled: bool = False
    mismatch: bool = False
    reconstruction: str = "unavailable"
    verified: bool = False
    problem: str = ""
    hints: tuple[Hint, ...] = ()
    receivers: frozenset[int] = frozenset()


@dataclass(frozen=True)
class Candidate:
    item: int
    name: str
    unlocks: int


@dataclass(frozen=True)
class DeliveryResult:
    # Uncertainty is deliberately not treated as rejection: don't send another
    # candidate when the first request may already have taken effect.
    outcome: str  # confirmed, rejected, uncertain
    message: str = ""


@dataclass(frozen=True)
class RuntimeConfig:
    address: str
    password: str = field(repr=False)
    players_dir: Path
    admin_slot: str | None = None
    room_password: str = field(default="", repr=False)


class BotRuntime(Protocol):
    async def start(self) -> None: ...
    def observations(self) -> list[SlotObservation]: ...
    async def candidates(self, name: str, revision: int) -> list[Candidate]: ...
    async def request_hint(self, name: str, item: int, revision: int, *, allowed: Callable[[], bool]) -> DeliveryResult: ...
    async def admin(self, command: str) -> DeliveryResult: ...
    async def close(self) -> None: ...


type RuntimeFactory = Callable[[RuntimeConfig, Callable[[], None], Callable[[str, str], None]], BotRuntime]


def stock_runtime(config: RuntimeConfig, changed: Callable[[], None], output: Callable[[str, str], None]) -> BotRuntime:
    """Lazy factory; activation and AP imports happen on the runtime's worker."""
    from multiverse_tracker.ap.stock import StockRuntime

    return StockRuntime(config, changed, output)


# Temporary compatibility for the bot package, removed with it in Task 8.
from multiverse_tracker.ap.bootstrap import bootstrap_engine as bootstrap_engine
