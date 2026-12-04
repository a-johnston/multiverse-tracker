from dataclasses import dataclass, field
from enum import StrEnum


class LocationGroup(StrEnum):
    """How a tracker entry is shown. Compares and sorts in declaration order, not alphabetically."""

    default = "default"
    hinted = "hinted"
    excluded = "excluded"
    excluded_glitched = "excluded_glitched"
    hinted_glitched = "hinted_glitched"
    glitched = "glitched"
    unconnected = "unconnected"
    out_of_logic = "out_of_logic"
    excluded_out_of_logic = "excluded_out_of_logic"

    @property
    def rank(self) -> int:
        return list(type(self)).index(self)

    def __lt__(self, other: str) -> bool:
        return self.rank < type(self)(other).rank

    def __le__(self, other: str) -> bool:
        return self.rank <= type(self)(other).rank

    def __gt__(self, other: str) -> bool:
        return self.rank > type(self)(other).rank

    def __ge__(self, other: str) -> bool:
        return self.rank >= type(self)(other).rank


@dataclass(frozen=True, slots=True)
class Entry:
    """One line of the tracker. id is None for an unconnected entrance.

    name is what to show, with any alias. base_name is what commands understand; empty if it's the same.
    """

    id: int | None
    name: str
    region: str
    group: LocationGroup
    base_name: str = field(default="", compare=False)


class GoMode(StrEnum):
    yes = "yes"
    glitched = "glitched"
    no = "no"


@dataclass(frozen=True, slots=True)
class Snapshot:
    entries: tuple[Entry, ...]
    in_logic_ids: frozenset[int]
    glitched_ids: frozenset[int]
    hinted_in_logic: int
    go_mode: GoMode
    stuck_count: int
    out_of_logic: tuple[Entry, ...] = ()  # Unchecked locations outside both normal and glitched logic.


@dataclass(frozen=True, slots=True)
class ReceivedItem:
    """An item the server sent this slot. location and player say where it was found."""

    item: int
    location: int
    player: int
    flags: int
