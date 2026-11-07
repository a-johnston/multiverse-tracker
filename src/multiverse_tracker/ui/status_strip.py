from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel


class StatusStrip(QLabel):
    def __init__(self):
        super().__init__(); self.setTextFormat(Qt.TextFormat.PlainText)

    def apply(self, msg):
        c = msg.counts
        text = (f'Checks {c.get("checked", 0)}/{c.get("total", 0)}   In logic {c.get("in_logic", 0)}   '
                f'Glitched {c.get("glitched", 0)}   Hinted {c.get("hinted", 0)}   Go mode: {msg.go_mode}')
        if isinstance(msg.bk_status, dict):
            b = msg.bk_status
            text += f'   BK: {b.get("state", "unknown")} {b.get("hints_used", "?")}/{b.get("cap", "?")}'
        self.setText(text)
