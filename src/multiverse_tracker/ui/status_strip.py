import time
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel

from multiverse_tracker.session.protocol import SnapshotMsg


class StatusStrip(QLabel):
    def __init__(self) -> None:
        super().__init__()
        self.setTextFormat(Qt.TextFormat.PlainText)

    def apply(self, msg: SnapshotMsg) -> None:
        c = msg.counts
        text = (
            f"Checks {c.get('checked', 0)}/{c.get('total', 0)}   In logic {c.get('in_logic', 0)}   "
            f"Glitched {c.get('glitched', 0)}   Hinted {c.get('hinted', 0)}   Go mode: {msg.go_mode}"
        )
        if isinstance(msg.bk_status, dict):
            b = msg.bk_status
            text += f"   BK: {b.get('state', 'unknown')} {b.get('hints_used', '?')}/{b.get('cap', '?')}"
            # Any client can write this key, so tolerate a value that isn't a time.
            when: Any = b.get("next_eligible_at")
            if type(when) in (int, float) and 0 < when < 2**40:
                text += time.strftime(", next %H:%M", time.localtime(when))
        self.setText(text)
