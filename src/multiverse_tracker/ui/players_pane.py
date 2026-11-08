import time

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton, QVBoxLayout, QWidget

from multiverse_tracker.session import protocol as p
from multiverse_tracker.ui.models import PALETTE, ModelIndex, Row, RowsModel, table


def relative_time(timestamp: float | None) -> str:
    if timestamp is None:
        return "never"
    minutes = max(0, int((time.time() - timestamp) / 60))
    if minutes == 0:
        return "just now"
    return f"{minutes} min ago" if minutes < 60 else f"{minutes // 60} h ago"


class PlayersModel(RowsModel):
    def __init__(self):
        super().__init__(
            [
                ("name", "Slot"),
                ("game", "Game"),
                ("state", "State"),
                ("in_logic", "In logic"),
                ("glitched", "Glitched"),
                ("checked", "Checked"),
                ("last_check", "Last check"),
                ("hint", ""),
            ]
        )

    def data(self, index: ModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if index.isValid():
            row = self.rows[index.row()]
            if role == Qt.ItemDataRole.ToolTipRole:
                if not row["yaml"]:
                    return f"{row['name']}\n{row['options']}"
                return f"{row['name']} · YAML: {row['yaml']}\n{row['options']}"
            if role == Qt.ItemDataRole.ForegroundRole and row["state"] == "Goal":
                return QColor("#999999")
            if role == Qt.ItemDataRole.ForegroundRole and row["state"] == "Error":
                return QColor(PALETTE["red"])
            if role == Qt.ItemDataRole.DisplayRole:
                if index.column() in (3, 4) and row[self.columns[index.column()][0]] is None:
                    return "–"  # A world that didn't load has no logic counts.
                if index.column() == 5:
                    return f"{row['checked']} / {row['total']}"
                if index.column() == 6:
                    return relative_time(row["last_check"])
        return super().data(index, role)


class PlayersPane(QWidget):
    hint_requested = Signal(str)
    assign_requested = Signal(str, str)
    login_requested = Signal(str)

    def __init__(self):
        super().__init__()
        self.admin = False
        self.yaml_names: list[str] = []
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
        self.view = table(self.model)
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
                self.model.index(0, 6), self.model.index(len(self.model.rows) - 1, 6), [Qt.ItemDataRole.DisplayRole]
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
            self.status.setText(message.status)
            self.model.replace(
                sorted(
                    message.rows,
                    key=lambda row: (
                        {"BK": 0, "Going": 1, "Goal": 2, "Error": 3}[row["state"]],
                        row["last_check"] if row["last_check"] is not None else float("-inf"),
                        row["name"],
                    ),
                )
            )
        for i, row in enumerate(self.model.rows):
            index = self.model.index(i, 7)
            button = self.view.indexWidget(index)
            if button is None:
                button = QPushButton("Hint next best")
                button.clicked.connect(lambda checked=False, name=row["name"]: self.hint_requested.emit(name))
                self.view.setIndexWidget(index, button)
            button.setVisible(self.admin and row["state"] != "Error")
        self.view.resizeColumnsToContents()

    def assignment_menu(self, row: Row) -> QMenu:
        menu = QMenu(self)
        choices = menu.addMenu("Assign YAML")
        for name in self.yaml_names:
            action = choices.addAction(name)
            action.setCheckable(True)
            action.setChecked(name == row["assigned"])
            action.triggered.connect(lambda checked=False, yaml_name=name: self.assign_requested.emit(row["name"], yaml_name))
        return menu

    def _context_menu(self, point: QPoint):
        index = self.view.indexAt(point)
        if index.isValid():
            menu = self.assignment_menu(self.model.rows[index.row()])
            menu.exec(self.view.viewport().mapToGlobal(point))
            menu.deleteLater()
