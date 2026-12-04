from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from collections.abc import Set as AbstractSet
from typing import TYPE_CHECKING

from multiverse_tracker.engine.snapshot import ReceivedItem

if TYPE_CHECKING:
    from multiverse_tracker.engine.logic import LogicEngine


def best_hint_item(
    engine: LogicEngine,
    slot_name: str,
    items: Iterable[ReceivedItem],
    missing: AbstractSet[int],
    open_hint_item_ids: AbstractSet[int],
) -> int | None:
    """Pick the unhinted item that opens the most new checks, breaking ties by name."""
    items = list(items)
    received = Counter(item.item for item in items)
    candidates = {}
    for code, name in engine.progression_pool(slot_name):
        if received[code]:
            received[code] -= 1
        elif code not in open_hint_item_ids:
            candidates[name] = code
    if not candidates:
        return None

    best_count = engine.count_with(slot_name, items, missing)
    best_item = None
    for name in sorted(candidates):
        count = engine.count_with(slot_name, items, missing, extra_names=[name])
        if count > best_count:
            best_count, best_item = count, candidates[name]
    return best_item
