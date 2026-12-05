from collections import deque

from PySide6.QtCore import Signal
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QTextEdit, QVBoxLayout, QWidget

from multiverse_tracker.session.protocol import Printed
from multiverse_tracker.ui import theme
from multiverse_tracker.ui.command_line import CommandLine

MAX_LINES = 5000


class ConsolePane(QWidget):
    submitted = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        self.view = QTextEdit()
        self.view.setReadOnly(True)
        self.view.document().setMaximumBlockCount(MAX_LINES)
        self.line = CommandLine()
        self.line.submitted.connect(self.submitted)
        layout.addWidget(self.view)
        layout.addWidget(self.line)
        self._messages: deque[Printed] = deque(maxlen=MAX_LINES)  # Kept to draw them again in new colors.

    def append(self, msg: Printed) -> None:
        self._messages.append(msg)
        bar = self.view.verticalScrollBar()
        old = bar.value()
        bottom = old >= bar.maximum() - 2
        self._insert(msg)
        bar.setValue(bar.maximum() if bottom else old)

    def recolor(self) -> None:
        """Draw the kept messages again with the current theme's colors."""
        bar = self.view.verticalScrollBar()
        old = bar.value()
        bottom = old >= bar.maximum() - 2
        self.view.clear()
        for msg in self._messages:
            self._insert(msg)
        bar.setValue(bar.maximum() if bottom else old)

    def _insert(self, msg: Printed) -> None:
        cursor = QTextCursor(self.view.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        if not self.view.document().isEmpty():
            cursor.insertBlock()
        for part in msg.parts:
            fmt = QTextCharFormat()
            name = str(part.get("color", ""))
            if (color := theme.color(name)) is not None:
                fmt.setForeground(color)
            elif name != "default" and QColor.isValidColorName(name):
                fmt.setForeground(QColor(name))
            # Otherwise the text uses the palette's text color, which follows the theme by itself.
            cursor.insertText(str(part.get("text", "")), fmt)
