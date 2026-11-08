"""Interactive hint passes. The tab owns preferences, not AP implementation details."""

from PySide6.QtCore import QItemSelectionModel, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from multiverse_tracker.address import InvalidAddress, normalize
from multiverse_tracker.session import protocol as p
from multiverse_tracker.ui.command_line import CommandLine
from multiverse_tracker.ui.models import ModelIndex, Row, RowsModel, table
from multiverse_tracker.ui.session_host import ProcessHost
from multiverse_tracker.ui.settings_dialog import choose_folder


class SlotsModel(RowsModel):
    def data(self, index: ModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        value = super().data(index, role)
        if role == Qt.ItemDataRole.DisplayRole and index.isValid():
            key = self.columns[index.column()][0]
            if key in {"connected", "opted_out", "goal", "go_mode"}:
                return "Yes" if value else "No"
            if key == "count" and value is None:
                return "Unknown"
        return value


class BotPane(QWidget):
    start_requested = Signal(str)

    def __init__(self, host: ProcessHost) -> None:
        super().__init__()
        self.host = host
        self.running = self.pending_start = self.pass_running = False
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.address, self.admin_slot, self.password, self.room_password, self.players_dir = (QLineEdit() for _ in range(5))
        self.admin_slot.setPlaceholderText("First YAML slot by name")
        for entry in (self.password, self.room_password):
            entry.setEchoMode(QLineEdit.EchoMode.Password)
        browse = QPushButton("Browse…")
        folder = QHBoxLayout()
        folder.addWidget(self.players_dir)
        folder.addWidget(browse)
        browse.clicked.connect(self.browse)
        form.addRow("Room address", self.address)
        form.addRow("Admin slot", self.admin_slot)
        form.addRow("Admin password", self.password)
        form.addRow("Room password (if needed)", self.room_password)
        form.addRow("Players YAML folder", folder)
        layout.addLayout(form)
        self.button = QPushButton("Start bot")
        self.button.clicked.connect(self.toggle)
        layout.addWidget(self.button)
        self.status = QLabel("Stopped — hints are sent only when you run a pass")
        layout.addWidget(self.status)
        self.model = SlotsModel(
            [
                ("name", "Slot"),
                ("count", "In logic"),
                ("state", "State"),
                ("hints_used", "Confirmed hints"),
                ("reserved", "Allowance used"),
                ("reconstruction", "Reconstruction"),
                ("connected", "Bot attached"),
                ("go_mode", "Go mode"),
                ("goal", "Goal complete"),
                ("opted_out", "Opt out"),
            ]
        )
        self.view = table(self.model)
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.view.selectionModel().selectionChanged.connect(self.update_bound)
        layout.addWidget(self.view)
        actions = QHBoxLayout()
        opt_out = QPushButton("Opt out / In selected")
        opt_out.clicked.connect(self.opt_out)
        acknowledge = QPushButton("Acknowledge uncertain delivery…")
        acknowledge.clicked.connect(self.acknowledge)
        actions.addWidget(opt_out)
        actions.addWidget(acknowledge)
        layout.addLayout(actions)
        self.options = QWidget()
        options = QFormLayout(self.options)
        self.scope = QComboBox()
        self.scope.addItems(["All included players", "Selected players"])
        self.only_stuck = QCheckBox("Only players with no checks in logic")
        self.only_stuck.setChecked(True)
        self.per_player = QSpinBox()
        self.per_player.setRange(1, 10)
        self.allowance = QSpinBox()
        self.allowance.setRange(0, 1000)
        self.allowance.setValue(10)
        self.allowance.setSpecialValueText("Unlimited")
        self.allow_unvalidated = QCheckBox("Allow experimental / unvalidated reconstructed logic")
        self.include_go_mode = QCheckBox("Include players already in go mode")
        options.addRow("Recipients", self.scope)
        options.addRow(self.only_stuck)
        options.addRow("Hints per player this pass", self.per_player)
        options.addRow("Per-player allowance for this seed", self.allowance)
        options.addRow(self.include_go_mode)
        options.addRow(self.allow_unvalidated)
        layout.addWidget(self.options)
        note = QLabel("Timing is controlled by you. Race mode, world restrictions, mismatches and opt-outs are never overridden.")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.scope.currentIndexChanged.connect(self.update_bound)
        self.per_player.valueChanged.connect(self.update_bound)
        self.allowance.valueChanged.connect(self.update_bound)
        pass_actions = QHBoxLayout()
        self.run_button = QPushButton()
        self.run_button.clicked.connect(self.run_pass)
        self.cancel_button = QPushButton("Cancel pass")
        self.cancel_button.clicked.connect(lambda: host.send(p.BotCancelPass()))
        pass_actions.addWidget(self.run_button)
        pass_actions.addWidget(self.cancel_button)
        layout.addLayout(pass_actions)
        self.progress = QLabel("No pass run")
        layout.addWidget(self.progress)
        self.admin_line = CommandLine()
        self.admin_line.setPlaceholderText("Admin /command (shared with Console)")
        self.admin_line.set_names(
            p.Names(
                [],
                [],
                [],
                [
                    "/help",
                    "/players",
                    "/hint",
                    "/hint_location",
                    "/options",
                    "/option",
                    "/save",
                    "/kick",
                    "/release",
                    "/collect",
                    "/alias",
                ],
            )
        )
        self.admin_line.submitted.connect(lambda text: host.send(p.BotAdmin(text)))
        layout.addWidget(self.admin_line)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(5000)
        layout.addWidget(self.log)
        self.update_bound()

    def browse(self) -> None:
        path = choose_folder(self, "Players YAML folder", self.players_dir.text())
        if path:
            self.players_dir.setText(path)

    def toggle(self) -> None:
        if self.running:
            self.host.send(p.BotStop())
            self.pending_start = False
            return
        try:
            address = normalize(self.address.text())
        except InvalidAddress:
            self.log.appendPlainText("Enter a valid room address.")
            return
        if not self.password.text() or not self.players_dir.text():
            self.log.appendPlainText("An admin password and players folder are required.")
            return
        self.host.send(
            p.BotStart(
                address,
                self.password.text(),
                self.players_dir.text(),
                self.admin_slot.text() or None,
                self.room_password.text(),
            )
        )
        self.start_requested.emit(self.players_dir.text())
        self.password.clear()
        self.room_password.clear()
        self.pending_start = self.running = True
        self.button.setText("Stop bot")
        self.update_bound()

    def selected(self) -> list[Row]:
        return [self.model.rows[index.row()] for index in self.view.selectionModel().selectedRows()]

    def opt_out(self) -> None:
        for row in self.selected():
            self.host.send(p.BotSetOptedOut(row["name"], not row["opted_out"]))

    def acknowledge(self) -> None:
        if self.pass_running:
            return
        rows = [r for r in self.selected() if r["state"] == "Uncertain delivery"]
        if (
            rows
            and QMessageBox.question(
                self,
                "Acknowledge uncertain delivery",
                "The hint may already have been delivered. Keep its allowance reserved and allow future manual passes? "
                "This will not resend or refund the hint.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            == QMessageBox.StandardButton.Yes
        ):
            for row in rows:
                self.host.send(p.BotAcknowledgePending(row["name"]))

    def update_bound(self, *_args) -> None:
        rows = self.selected() if self.scope.currentIndex() == 1 else self.model.rows
        maximum = sum(
            min(self.per_player.value(), max(0, self.allowance.value() - row["reserved"]))
            if self.allowance.value()
            else self.per_player.value()
            for row in rows
            if not row["opted_out"]
        )
        self.run_button.setText(f"Run hint pass — up to {maximum} hints")
        self.run_button.setEnabled(self.running and not self.pass_running and maximum > 0)
        self.cancel_button.setEnabled(self.pass_running)
        self.options.setEnabled(not self.pass_running)

    def run_pass(self) -> None:
        if not self.running or self.pass_running:
            return
        names = [row["name"] for row in self.selected()] if self.scope.currentIndex() == 1 else []
        if self.scope.currentIndex() == 1 and not names:
            return  # an empty selection must never accidentally mean everyone
        self.host.send(
            p.BotRunPass(
                names,
                self.only_stuck.isChecked(),
                self.per_player.value(),
                self.allowance.value(),
                self.allow_unvalidated.isChecked(),
                self.include_go_mode.isChecked(),
            )
        )
        self.pass_running = True
        self.progress.setText("Starting pass…")
        self.update_bound()

    def apply(self, message: p.Message) -> None:
        if isinstance(message, p.BotStatus):
            if message.message == "Bot ready" and self.pending_start:
                return
            self.pending_start = False
            self.running = message.running
            if not message.running:
                self.pass_running = False
            self.status.setText(message.message)
            self.button.setText("Stop bot" if self.running else "Start bot")
        elif isinstance(message, p.BotSlots):
            selected = {row["name"] for row in self.selected()}
            self.model.replace(message.rows)
            for i, row in enumerate(self.model.rows):
                if row["name"] in selected:
                    self.view.selectionModel().select(
                        self.model.index(i, 0),
                        QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows,
                    )
        elif isinstance(message, p.BotPassStatus):
            self.pass_running = message.running
            self.progress.setText(
                f"{message.message}: {message.completed}/{message.total}; "
                f"{message.confirmed} confirmed, {message.skipped} skipped, {message.uncertain} uncertain"
            )
        elif isinstance(message, p.BotLog):
            self.log.appendPlainText(message.line)
        elif isinstance(message, p.BotAdminOutput):
            self.log.appendPlainText(message.text)
        self.update_bound()
