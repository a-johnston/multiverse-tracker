from PySide6.QtCore import Signal
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QTextEdit, QVBoxLayout, QWidget

from multiverse_tracker.session.protocol import Printed
from multiverse_tracker.ui.command_line import CommandLine
from multiverse_tracker.ui.models import PALETTE


class ConsolePane(QWidget):
    submitted = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        self.view = QTextEdit()
        self.view.setReadOnly(True)
        self.view.document().setMaximumBlockCount(5000)
        self.line = CommandLine()
        self.line.submitted.connect(self.submitted)
        layout.addWidget(self.view)
        layout.addWidget(self.line)

    def append(self, msg: Printed) -> None:
        bar = self.view.verticalScrollBar()
        old = bar.value()
        bottom = old >= bar.maximum() - 2
        cursor = QTextCursor(self.view.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        if not self.view.document().isEmpty():
            cursor.insertBlock()
        for part in msg.parts:
            fmt = QTextCharFormat()
            color = part.get("color", "default")
            color = PALETTE.get(color, color)
            if QColor.isValidColorName(color):
                fmt.setForeground(QColor(color))
            cursor.insertText(str(part.get("text", "")), fmt)
        bar.setValue(bar.maximum() if bottom else old)
