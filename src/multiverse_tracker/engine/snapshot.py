from dataclasses import dataclass, field
from enum import IntEnum, StrEnum
from itertools import chain

_EXCLUDED = 0b01
_OUT_OF_LOGIC = 0b10


class LocationGroup(IntEnum):
    """High bits hold the sort rank; low two bits hold filter flags.

    Declared in descending Checks sort order, also used to group snapshots.
    """

    hinted = 8 << 2
    default = 7 << 2
    hinted_glitched = 6 << 2
    glitched = 5 << 2
    out_of_logic = (4 << 2) | _OUT_OF_LOGIC
    excluded = (3 << 2) | _EXCLUDED
    excluded_glitched = (2 << 2) | _EXCLUDED
    excluded_out_of_logic = (1 << 2) | _EXCLUDED | _OUT_OF_LOGIC
    unconnected = 0

    @property
    def is_excluded(self) -> bool:
        return bool(self & _EXCLUDED)

    @property
    def is_out_of_logic(self) -> bool:
        return bool(self & _OUT_OF_LOGIC)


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
    ignored_count: int = 0  # Only unchecked locations, including any already excluded by the world.

    @property
    def in_logic_count(self) -> int:
        return sum(entry.group in {LocationGroup.default, LocationGroup.hinted} for entry in self.entries)

    @property
    def glitched_count(self) -> int:
        return sum(entry.group in {LocationGroup.glitched, LocationGroup.hinted_glitched} for entry in self.entries)

    @property
    def excluded_count(self) -> int:
        return sum(entry.group.is_excluded for entry in chain(self.entries, self.out_of_logic))

    def logic_label(self, location: int) -> str:
        """How an unchecked location of this slot shows in Hints."""
        if location in self.in_logic_ids:
            return "In logic"
        return "Glitched" if location in self.glitched_ids else "Not in logic"


@dataclass(frozen=True, slots=True)
class ReceivedItem:
    """An item the server sent this slot. location and player say where it was found."""

    item: int
    location: int
    player: int
    flags: int
