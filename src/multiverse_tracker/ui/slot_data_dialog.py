"""Inspect server slot data and run a one-off local preview with JSON overrides."""

import json
from collections.abc import Callable

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QLabel,
    QLineEdit,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from multiverse_tracker.session import protocol as p


class SlotDataDialog(QDialog):
    command = Signal(object)

    def __init__(self, parent: QWidget, slot: int, name: str, next_request: Callable[[], int]) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Slot data — {name}")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(780, 520)
        self._slot, self._next_request = slot, next_request
        self._request = 0
        layout = QVBoxLayout(self)
        help_text = QLabel(
            'Edit only the Override column. Enter JSON (for example 0, false, or "text"); '
            "leave a cell blank to keep the server value. Nothing is sent back to the room."
        )
        help_text.setWordWrap(True)
        layout.addWidget(help_text)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Find a field")
        self.filter.textChanged.connect(self._filter_fields)
        layout.addWidget(self.filter)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Field", "Server value", "Override"])
        self.table.verticalHeader().hide()
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        self.table.setColumnWidth(0, 240)
        self.table.setColumnWidth(1, 245)
        self.table.cellChanged.connect(self._edit_changed)
        layout.addWidget(self.table)
        self.preview_status = QLabel()
        self.preview_status.setTextFormat(Qt.TextFormat.PlainText)
        self.preview_status.setWordWrap(True)
        self.preview_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.preview_status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        self.preview = buttons.addButton("Preview logic", QDialogButtonBox.ButtonRole.ActionRole)
        self.preview.clicked.connect(self._preview)
        self.reset = buttons.addButton("Reset overrides", QDialogButtonBox.ButtonRole.ResetRole)
        self.reset.clicked.connect(self._reset)
        self.reload = buttons.addButton("Reload slot data", QDialogButtonBox.ButtonRole.ActionRole)
        self.reload.clicked.connect(self.load)
        layout.addWidget(buttons)
        self._set_editing(False)

    def _set_editing(self, enabled: bool) -> None:
        self.table.setEnabled(enabled)
        self.preview.setEnabled(enabled)
        self.reset.setEnabled(enabled)

    def load(self) -> None:
        self._set_editing(False)
        self.preview_status.setText("Loading slot data…")
        self._request = self._next_request()
        self.command.emit(p.RequestSlotData(self._request, self._slot))

    def apply(self, message: p.SlotData | p.SlotDataPreview) -> None:
        if message.request != self._request:
            return
        if isinstance(message, p.SlotData):
            with QSignalBlocker(self.table):
                self.table.setRowCount(0)
                self.table.setRowCount(len(message.values))
                for row, (key, value) in enumerate(sorted(message.values.items())):
                    for column, text in enumerate((key, json.dumps(value, ensure_ascii=False), "")):
                        cell = QTableWidgetItem(text)
                        if column != 2:
                            cell.setFlags(cell.flags() & ~Qt.ItemFlag.ItemIsEditable)
                        cell.setToolTip(text)
                        self.table.setItem(row, column, cell)
            self._filter_fields(self.filter.text())
            self._set_editing(bool(message.values))
            self.preview_status.setText(message.message)
        else:
            self.reload.setEnabled(True)
            self._set_editing(True)
            if message.counts:
                counts = message.counts
                self.preview_status.setText(
                    f"Simulated — In logic: {counts['in_logic']}   Glitched: {counts['glitched']}   "
                    f"Excluded: {counts['excluded']}\n{message.message}"
                )
            else:
                self.preview_status.setText(message.message)

    def _cell(self, row: int, column: int) -> QTableWidgetItem:
        cell = self.table.item(row, column)
        assert cell is not None  # Every row is populated in apply().
        return cell

    def _filter_fields(self, text: str) -> None:
        for row in range(self.table.rowCount()):
            self.table.setRowHidden(row, text.casefold() not in self._cell(row, 0).text().casefold())

    def _edit_changed(self, row: int, column: int) -> None:
        if column == 2:
            cell = self._cell(row, column)
            with QSignalBlocker(self.table):
                cell.setToolTip(cell.text())
            self.preview_status.clear()

    def _reset(self) -> None:
        for row in range(self.table.rowCount()):
            self._cell(row, 2).setText("")
        self.preview_status.clear()

    def _preview(self) -> None:
        overrides = {}
        for row in range(self.table.rowCount()):
            raw = self._cell(row, 2).text().strip()
            if not raw:
                continue
            key = self._cell(row, 0).text()
            try:
                value = json.loads(raw)
                json.dumps(value, allow_nan=False)
            except (ValueError, OverflowError, RecursionError):
                self.preview_status.setText(f"{key}: enter a valid JSON value, or leave the override blank.")
                return
            overrides[key] = value
        self._set_editing(False)
        self.reload.setEnabled(False)
        self.preview_status.setText("Simulating local logic…")
        self._request = self._next_request()
        self.command.emit(p.PreviewSlotData(self._request, self._slot, overrides))
