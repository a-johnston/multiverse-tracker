"""Best-effort presence. Feed joins/parts once, from the admin connection."""

from collections import Counter


class PresenceTracker:
    def __init__(self, bot_tag):
        self.bot_tag = bot_tag
        self._counts = Counter()

    def on_join(self, slot, tags):
        if self.bot_tag not in tags:
            self._counts[slot] += 1

    def on_part(self, slot):
        self._counts[slot] = max(0, self._counts[slot] - 1)

    def on_check(self, slot):
        self._counts[slot] = max(1, self._counts[slot])

    def is_present(self, slot):
        return self._counts[slot] > 0

    def reset(self):
        self._counts.clear()
