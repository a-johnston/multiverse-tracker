from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel

from multiverse_tracker.session.protocol import SnapshotMsg


class StatusStrip(QLabel):
    def __init__(self) -> None:
        super().__init__()
        self.setTextFormat(Qt.TextFormat.PlainText)

    def clear(self) -> None:
        super().clear()
        self.setToolTip("")

    def apply(self, msg: SnapshotMsg) -> None:
        c = msg.counts
        checks = f"Checks {c.get('checked', 0)}/{c.get('total', 0)}"
        if not msg.logic_available:
            self.setToolTip("")
            self.setText(f"{checks}   Logic unavailable")
            return
        skipped = c.get("excluded", 0) + c.get("ignored", 0)
        skipped_text = f"Skipped {skipped}   " if skipped else ""
        self.setToolTip(
            f"Unchecked: {c.get('excluded', 0)} excluded, {c.get('ignored', 0)} ignored. The room total includes them."
            if skipped
            else ""
        )
        self.setText(
            f"{checks}   In logic {c.get('in_logic', 0)}   "
            f"Glitched {c.get('glitched', 0)}   Hinted {c.get('hinted', 0)}   {skipped_text}Go mode: {msg.go_mode}"
        )
