import time
from datetime import UTC, datetime
from itertools import count

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QPushButton, QVBoxLayout, QWidget

from multiverse_tracker.fuzzy import DEFAULT_SEARCH, SearchOptions
from multiverse_tracker.session import protocol as p
from multiverse_tracker.ui.models import PALETTE, ModelIndex, Row, RowsModel, TrackerTable
from multiverse_tracker.ui.slot_data_dialog import SlotDataDialog


def relative_time(timestamp: float | None) -> str:
    if timestamp is None:
        return "–"
    minutes = max(0, int((time.time() - timestamp) / 60))
    if minutes == 0:
        return "just now"
    return f"{minutes} min ago" if minutes < 60 else f"{minutes // 60} h ago"


def row_details(row: Row) -> str:
    yaml = row["yaml"] or (row["assigned"] if row["assigned"] != row["name"] else "")
    title = f"{row['name']} · YAML: {yaml}" if yaml else row["name"]
    return f"{title}\n{row['options']}"


class PlayersModel(RowsModel):
    def __init__(self):
        super().__init__(
            [
                ("name", "Slot"),
                ("game", "Game"),
                ("state", "State"),
                ("in_logic", "In logic"),
                ("glitched", "Glitched"),
                ("skipped", "Skipped"),
                ("checked", "Checked"),
                ("last_check", "Last check"),
                ("hint", "Hint"),
            ]
        )

    def display_value(self, row: Row, column: int):
        key = self.columns[column][0]
        if key in ("in_logic", "glitched") and row[key] is None:
            return "–"  # A world that didn't load has no logic counts.
        if key == "skipped":
            return "–" if row.get("excluded") is None else row["excluded"] + row["ignored"]
        if key == "checked":
            checked = "–" if row["checked"] is None else row["checked"]
            total = "–" if row["total"] is None else row["total"]
            return f"{checked} / {total}"
        if key == "last_check":
            return relative_time(row["last_check"])
        return super().display_value(row, column)

    def data(self, index: ModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if index.isValid():
            row = self.rows[index.row()]
            column = index.column()
            key = self.columns[column][0]
            if role == Qt.ItemDataRole.ToolTipRole:
                if key == "checked":
                    checked, total = row["checked"], row["total"]
                    if checked is not None and total is not None and total > 0:
                        return f"{checked}/{total} ({checked / total:.1%})"
                if key == "last_check" and row["last_check"] is not None:
                    local = datetime.fromtimestamp(row["last_check"], UTC).astimezone()
                    return f"{self.display_value(row, column)} ({local:%Y-%m-%d %H:%M:%S %Z})"
                if key == "skipped" and row.get("excluded") is not None:
                    return f"{row['excluded'] + row['ignored']} unchecked ({row['excluded']} excluded, {row['ignored']} ignored)"
            if role == Qt.ItemDataRole.TextAlignmentRole and 3 <= column <= 7:
                return Qt.AlignmentFlag.AlignCenter.value
            if role == Qt.ItemDataRole.ForegroundRole and row["state"] == "Goal":
                return QColor("#999999")
            if role == Qt.ItemDataRole.ForegroundRole and row["state"] == "Error":
                return QColor(PALETTE["red"])
        return super().data(index, role)


class PlayersPane(QWidget):
    hint_requested = Signal(str)
    assign_requested = Signal(str, str)
    login_requested = Signal(str)
    slot_data_command = Signal(object)

    def __init__(self):
        super().__init__()
        self.admin = False
        self.yaml_names: list[str] = []
        self._slot_data_dialog: SlotDataDialog | None = None
        self._search_options = DEFAULT_SEARCH
        self._slot_data_requests = count(1)
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.setPlaceholderText("Admin password")
        self.login = QPushButton("Log in")
        self.login.clicked.connect(self._login)
        self.password.returnPressed.connect(self._login)
        admin = QHBoxLayout()
        admin.addWidget(self.password)
        admin.addWidget(self.login)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.model = PlayersModel()
        self.view = TrackerTable(
            self.model,
            (
                "Player nickname",
                "A longer game title",
                "No YAML",
                "In logic",
                "Glitched",
                "Skipped",
                "0000 / 0000",
                "999 min ago",
            ),
        )
        header = self.view.horizontalHeader()
        self._hint_column = self.model.columnCount() - 1
        self._last_check_column = next(i for i, (key, _) in enumerate(self.model.columns) if key == "last_check")
        header.setSectionResizeMode(self._hint_column, QHeaderView.ResizeMode.ResizeToContents)
        self.view.hideColumn(self._hint_column)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self._context_menu)
        layout = QVBoxLayout(self)
        layout.addLayout(admin)
        layout.addWidget(self.status)
        layout.addWidget(self.view)
        self.timer = QTimer(self)
        self.timer.setInterval(30000)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

    def _tick(self):
        if self.model.rows:
            self.model.dataChanged.emit(
                self.model.index(0, self._last_check_column),
                self.model.index(len(self.model.rows) - 1, self._last_check_column),
                [Qt.ItemDataRole.DisplayRole],
            )

    def _login(self):
        password = self.password.text()
        self.password.clear()
        self.login_requested.emit(password)

    def apply(self, message: p.Players | p.AdminState):
        if isinstance(message, p.AdminState):
            self.admin = message.admin
        else:
            self.yaml_names = message.yaml_names
            status = message.status
            if message.rows and self.yaml_names:
                status = " ".join(filter(None, (status, "Right-click a slot to assign a YAML.")))
            elif any(row["state"] == "No YAML" for row in message.rows):
                status = " ".join(filter(None, (status, "No usable YAMLs found. Check the Players folder in Settings.")))
            if any(row["state"] == "Error" for row in message.rows):
                status = " ".join(filter(None, (status, "Right-click an Error row and choose Copy slot details.")))
            self.status.setText(status)
            self.model.replace(
                sorted(
                    message.rows,
                    key=lambda row: (
                        {"BK": 0, "Going": 1, "Goal": 2, "No YAML": 3, "Waiting": 4, "Error": 5}[row["state"]],
                        row["last_check"] if row["last_check"] is not None else float("-inf"),
                        row["name"],
                    ),
                )
            )
        can_hint = self.admin and any(row["can_hint"] for row in self.model.rows)
        changed = self.view.isColumnHidden(self._hint_column) == can_hint
        if changed:
            self.view.setColumnHidden(self._hint_column, not can_hint)
        if can_hint:
            for i, row in enumerate(self.model.rows):
                index = self.model.index(i, self._hint_column)
                if row["can_hint"] and self.view.indexWidget(index) is None:
                    button = QPushButton("Hint next best")
                    button.clicked.connect(lambda checked=False, name=row["name"]: self.hint_requested.emit(name))
                    self.view.setIndexWidget(index, button)
        if changed and self.view.isVisible():
            if can_hint:
                self.view.resizeColumnToContents(self._hint_column)
            self.view.fit_columns()

    def set_search_options(self, options: SearchOptions) -> None:
        self._search_options = options
        if self._slot_data_dialog is not None:
            self._slot_data_dialog.set_search_options(options)

    def _open_slot_data(self, row: Row) -> None:
        self.close_slot_data()
        dialog = SlotDataDialog(self, row["slot"], row["name"], lambda: next(self._slot_data_requests))
        dialog.set_search_options(self._search_options)
        self._slot_data_dialog = dialog
        dialog.command.connect(self.slot_data_command)
        dialog.finished.connect(lambda _: setattr(self, "_slot_data_dialog", None))
        dialog.open()
        dialog.load()

    def apply_slot_data(self, message: p.SlotData | p.SlotDataPreview) -> None:
        if self._slot_data_dialog is not None:
            self._slot_data_dialog.apply(message)

    def close_slot_data(self) -> None:
        if self._slot_data_dialog is not None:
            self._slot_data_dialog.reject()

    def assignment_menu(self, row: Row) -> QMenu:
        menu = QMenu(self)
        choices = menu.addMenu("Assign YAML")
        choices.setEnabled(bool(self.yaml_names))
        for name in self.yaml_names:
            action = choices.addAction(name)
            action.setCheckable(True)
            action.setChecked(name == row["assigned"])
            action.triggered.connect(lambda checked=False, yaml_name=name: self.assign_requested.emit(row["name"], yaml_name))
        menu.addAction("Slot data…", lambda: self._open_slot_data(row))
        copy = menu.addAction("Copy slot details")
        copy.triggered.connect(lambda: QApplication.clipboard().setText(f"{row['game']} · {row['state']}\n{row_details(row)}"))
        return menu

    def _context_menu(self, point: QPoint):
        index = self.view.indexAt(point)
        if index.isValid():
            menu = self.assignment_menu(self.model.rows[index.row()])
            menu.exec(self.view.viewport().mapToGlobal(point))
            menu.deleteLater()
