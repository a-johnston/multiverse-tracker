"""Best-effort presence. Feed joins/parts once, from the admin connection."""

from collections import Counter
from collections.abc import Collection


class PresenceTracker:
    def __init__(self, bot_tag: str) -> None:
        self.bot_tag = bot_tag
        self._counts: Counter[int | None] = Counter()

    def on_join(self, slot: int, tags: Collection[str]) -> None:
        if self.bot_tag not in tags:
            self._counts[slot] += 1

    def on_part(self, slot: int) -> None:
        self._counts[slot] = max(0, self._counts[slot] - 1)

    def on_check(self, slot: int) -> None:
        self._counts[slot] = max(1, self._counts[slot])

    def is_present(self, slot: int | None) -> bool:
        return self._counts[slot] > 0

    def reset(self) -> None:
        self._counts.clear()
