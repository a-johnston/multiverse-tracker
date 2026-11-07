"""Hint ranking is independent of networking and policy; revise it here."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from typing import TYPE_CHECKING

from multiverse_tracker.engine.snapshot import ReceivedItem

if TYPE_CHECKING:
    from multiverse_tracker.engine.logic import LogicEngine


@dataclass(frozen=True)
class Ranked:
    item_id: int
    name: str
    unlock: int

    def reason(self) -> str:
        return f"{self.name}: unlock {self.unlock}"


def rank(
    engine: LogicEngine,
    slot_name: str,
    items: Iterable[ReceivedItem],
    missing: AbstractSet[int],
    open_hint_item_ids: AbstractSet[int],
    *,
    count_excluded: bool = False,
) -> list[Ranked]:
    items = list(items)
    received = Counter(item.item for item in items)
    pool = engine.progression_pool(slot_name)
    remaining = []
    for code, name in pool:
        if received[code]:
            received[code] -= 1
        elif code not in open_hint_item_ids:
            remaining.append((code, name))
    if not remaining:
        return []
    candidates = {name: code for code, name in remaining}

    def count(extra: Iterable[str] = (), without: Iterable[str] = ()) -> int:
        return engine.count_with(
            slot_name,
            items,
            missing,
            extra_names=extra,
            without_names=without,
            count_excluded=count_excluded,
        )

    base = count()
    results = [Ranked(code, name, count([name]) - base) for name, code in candidates.items()]
    # Zero-immediate-unlock chains still get a deterministic candidate without
    # pretending that an all-items counterfactual measures global usefulness.
    return sorted(results, key=lambda item: (-item.unlock, item.name))
