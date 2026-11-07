"""Fuzzy popup above the command line, with literal-text history."""

import html
import re
import shlex

from PySide6.QtCore import QAbstractListModel, QModelIndex, QPoint, QSize, Qt
from PySide6.QtGui import QAbstractTextDocumentLayout, QPalette, QTextDocument
from PySide6.QtWidgets import QLineEdit, QListView, QStyle, QStyledItemDelegate

from multiverse_tracker.fuzzy import match
from multiverse_tracker.session.protocol import Names


def sensitive_command(text):
    try:
        tokens = shlex.split(text)
    except ValueError:
        tokens = text.split()
    if tokens and tokens[0].lower() == "!admin":
        tokens = tokens[1:]
    return bool(
        tokens
        and (
            tokens[0].lower() in ("login", "logout")
            or (
                tokens[0].lower() == "/option"
                and len(tokens) > 1
                and tokens[1].lower() == "server_password"
            )
        )
    )


def completion_context(text):
    stripped = text.lstrip()
    start = len(text) - len(stripped)
    if not stripped.startswith(("!", "/")):
        return "none", "", len(text)
    if not re.search(r"\s", stripped):
        return "command", stripped, start
    command, query = re.split(r"\s+", stripped, maxsplit=1)
    offset = len(text) - len(query)
    if command in ("!hint", "/manually_collect"):
        return "item", query, offset
    if command in (
        "!hint_location",
        "/ignore",
        "/unignore",
        "/explain",
        "/get_logical_path",
    ):
        return "location", query, offset
    return "none", "", len(text)


class CompletionModel(QAbstractListModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.matches = []

    def rowCount(self, parent=None):
        return 0 if parent is not None and parent.isValid() else len(self.matches)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        value = self.matches[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return value.text
        if role == Qt.ItemDataRole.UserRole:
            return value.positions

    def replace(self, values):
        self.beginResetModel()
        self.matches = values
        self.endResetModel()


class HighlightDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        painter.save()
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect, option.palette.highlight())
        document = QTextDocument()
        document.setDefaultFont(option.font)
        positions = set(index.data(Qt.ItemDataRole.UserRole) or ())
        document.setHtml(
            "".join(
                f"<b><u>{html.escape(c)}</u></b>" if i in positions else html.escape(c)
                for i, c in enumerate(index.data())
            )
        )
        context = QAbstractTextDocumentLayout.PaintContext()
        context.palette.setColor(QPalette.ColorRole.Text, option.palette.text().color())
        painter.translate(option.rect.topLeft())
        document.documentLayout().draw(painter, context)
        painter.restore()

    def sizeHint(self, option, index):
        return QSize(350, option.fontMetrics.height() + 10)


class CommandLine(QLineEdit):
    from PySide6.QtCore import Signal

    submitted = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.names = Names([], [], [], [])
        self.history = []
        self._history_index = 0
        self._draft = ""
        self.popup = QListView(self)
        self.popup.setWindowFlags(
            Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint
        )
        self.popup.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.popup.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.model = CompletionModel(self)
        self.popup.setModel(self.model)
        self.popup.setItemDelegate(HighlightDelegate(self.popup))
        self.popup.clicked.connect(lambda index: self._accept(False))
        self.textEdited.connect(self.refresh)

    def set_names(self, names):
        self.names = names
        self.refresh()

    def popup_items(self):
        return [value.text for value in self.model.matches]

    def refresh(self, *_):
        kind, query, self._offset = completion_context(self.text())
        candidates = {
            "command": self.names.commands,
            "item": self.names.items + self.names.item_groups,
            "location": self.names.locations,
        }.get(kind, [])
        values = match(query, candidates, limit=20) if kind != "none" else []
        self.model.replace(values)
        if not values or not self.isVisible():
            self.popup.hide()
            return
        height = min(8, len(values)) * (self.fontMetrics().height() + 10) + 8
        point = self.mapToGlobal(QPoint(0, -height))
        screen = self.screen().availableGeometry()
        point.setX(
            max(screen.left(), min(point.x(), screen.right() - max(350, self.width())))
        )
        if point.y() < screen.top():
            point = self.mapToGlobal(QPoint(0, self.height()))
        self.popup.setGeometry(point.x(), point.y(), max(350, self.width()), height)
        # With nothing typed there's no best match, and Enter must not pick one: "!hint " followed by
        # Enter would spend hint points on whichever item sorts first.
        self.popup.show()
        self.popup.setCurrentIndex(self.model.index(0, 0) if query else QModelIndex())

    def _accept(self, submit=True):
        value = self.text()
        if self.popup.isVisible() and self.popup.currentIndex().isValid():
            value = value[: self._offset] + self.popup.currentIndex().data()
        self.popup.hide()
        if not submit:
            self.setText(value)
            self.setFocus()
            return
        if value:
            if not sensitive_command(value):
                if not self.history or self.history[-1] != value:
                    self.history.append(value)
                self.history = self.history[-500:]
            self.submitted.emit(value)
        self.clear()
        self._history_index = len(self.history)
        self._draft = ""

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._accept()
            return
        if key == Qt.Key.Key_Escape:
            self.popup.hide()
            return
        if key == Qt.Key.Key_Tab and self.popup.isVisible():
            self._accept(False)
            return
        if key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            delta = -1 if key == Qt.Key.Key_Up else 1
            if self.popup.isVisible():
                row = max(
                    0,
                    min(
                        self.model.rowCount() - 1,
                        self.popup.currentIndex().row() + delta,
                    ),
                )
                self.popup.setCurrentIndex(self.model.index(row, 0))
            else:
                if self._history_index == len(self.history):
                    self._draft = self.text()
                self._history_index = max(
                    0, min(len(self.history), self._history_index + delta)
                )
                self.setText(
                    self.history[self._history_index]
                    if self._history_index < len(self.history)
                    else self._draft
                )
            return
        super().keyPressEvent(event)

    def focusOutEvent(self, event):
        self.popup.hide()
        super().focusOutEvent(event)
