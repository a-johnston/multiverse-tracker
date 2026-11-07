from PySide6.QtCore import Signal
from PySide6.QtGui import QTextCursor, QTextCharFormat, QColor
from PySide6.QtWidgets import QWidget, QVBoxLayout, QTextEdit, QLineEdit
from multiverse_tracker.ui.models import PALETTE
from multiverse_tracker.ui.command_line import CommandLine


class ConsolePane(QWidget):
    submitted = Signal(str)
    def __init__(self):
        super().__init__(); layout = QVBoxLayout(self)
        self.view = QTextEdit(); self.view.setReadOnly(True); self.view.document().setMaximumBlockCount(5000)
        self.line = CommandLine(); self.line.submitted.connect(self.submitted)
        layout.addWidget(self.view); layout.addWidget(self.line)

    def _submit(self):
        value = self.line.text(); self.line.clear()
        if value: self.submitted.emit(value)

    def append(self, msg):
        bar = self.view.verticalScrollBar(); old = bar.value(); bottom = old >= bar.maximum() - 2
        cursor = QTextCursor(self.view.document()); cursor.movePosition(QTextCursor.MoveOperation.End)
        if not self.view.document().isEmpty(): cursor.insertBlock()
        for part in msg.parts:
            fmt = QTextCharFormat(); color = part.get('color', 'default')
            color = PALETTE.get(color, color)
            if QColor.isValidColorName(color): fmt.setForeground(QColor(color))
            cursor.insertText(str(part.get('text', '')), fmt)
        bar.setValue(bar.maximum() if bottom else old)
