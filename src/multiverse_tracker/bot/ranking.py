"""Hint ranking is independent of networking and policy; revise it here."""

from collections import Counter
from dataclasses import dataclass


@dataclass(frozen=True)
class Ranked:
    item_id: int
    name: str
    unlock: int
    necessity: int

    def reason(self):
        return f"{self.name}: unlock {self.unlock}, necessity {self.necessity}"


def rank(
    engine, slot_name, items, missing, open_hint_item_ids, *, count_excluded=False
):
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
    all_names = [name for _, name in remaining]

    def count(extra=(), without=()):
        return engine.count_with(
            slot_name,
            items,
            missing,
            extra_names=extra,
            without_names=without,
            count_excluded=count_excluded,
        )

    base, all_count = count(), count(all_names)
    results = [
        Ranked(code, name, count([name]) - base, all_count - count(all_names, [name]))
        for name, code in candidates.items()
    ]
    return sorted(results, key=lambda item: (-item.unlock, -item.necessity, item.name))
