import base64
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QDockWidget,
    QInputDialog,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QToolBar,
    QWidget,
)

from multiverse_tracker import settings
from multiverse_tracker.ap.install import InstallError, read_version
from multiverse_tracker.session import protocol as p
from multiverse_tracker.storage import atomic_json, read_json
from multiverse_tracker.ui.bot_pane import BotPane
from multiverse_tracker.ui.checks_pane import ChecksPane
from multiverse_tracker.ui.connection_bar import ConnectionBar
from multiverse_tracker.ui.console_pane import ConsolePane
from multiverse_tracker.ui.hints_pane import HintsPane
from multiverse_tracker.ui.routing import route_console_input
from multiverse_tracker.ui.session_host import BotHost, ProcessHost
from multiverse_tracker.ui.settings_dialog import SettingsDialog
from multiverse_tracker.ui.status_strip import StatusStrip

STATE_VERSION = 2


class MainWindow(QMainWindow):
    def __init__(self, host: ProcessHost, settings_path: Path, *, bot_host: ProcessHost | None = None) -> None:
        super().__init__()
        self.host = host
        self.settings_path = Path(settings_path)
        self.settings = settings.load(self.settings_path)
        self.state_path = self.settings_path.with_name("ui_state.json")
        self.setWindowTitle("Multiverse Tracker")
        self.resize(1000, 700)
        self.setDockNestingEnabled(True)
        self.setDockOptions(self.dockOptions() & ~QMainWindow.DockOption.AnimatedDocks)
        center = QWidget()
        center.setMaximumHeight(0)
        self.setCentralWidget(center)
        self.bar = ConnectionBar()
        toolbar = QToolBar("Connection", self)
        toolbar.setObjectName("Connection")
        toolbar.setMovable(False)
        toolbar.addWidget(self.bar)
        self.addToolBar(toolbar)
        self.bar.address.setText(self.settings.last_address)
        self.bar.name.setText(self.settings.last_name)
        self.password = ""
        self.docks: dict[str, QDockWidget] = {}
        self.view_menu = self.menuBar().addMenu("View")
        self.checks, self.hints, self.console = ChecksPane(), HintsPane(), ConsolePane()
        self.strip = StatusStrip()
        self.statusBar().addPermanentWidget(self.strip)
        for name, pane in [
            ("Checks", self.checks),
            ("Hints", self.hints),
            ("Console", self.console),
        ]:
            self.add_pane(name, pane)
        self.checks.ignore_requested.connect(lambda code: host.send(p.Ignore(code)))
        self.checks.explain_requested.connect(lambda name: host.send(p.Input("/explain " + name)))
        self.hints.status_changed.connect(lambda player, location, status: host.send(p.SetHintStatus(player, location, status)))
        self.bot_host = bot_host if bot_host is not None else BotHost(self)
        self.bot = BotPane(self.bot_host)
        self.bot.address.setText(self.settings.last_address)
        self.bot.admin_slot.setText(self.settings.last_name)
        self.bot.players_dir.setText(self.settings.players_dir)
        self.bot.start_requested.connect(self._remember_players_dir)
        self.add_pane("Bot", self.bot, hidden=True)
        action = self.docks["Bot"].toggleViewAction()
        action.setText("Bot tab")
        action.triggered.connect(self._show_bot)
        self.bot_host.message.connect(self.on_bot_message)
        self.bot_host.crashed.connect(self._bot_crashed)
        self.console.submitted.connect(self.console_input)
        self.tabifyDockWidget(self.docks["Checks"], self.docks["Hints"])
        self.tabifyDockWidget(self.docks["Checks"], self.docks["Console"])
        self.docks["Checks"].raise_()
        self.menuBar().addAction("Settings…", self.configure)
        self._restore()
        self.bar.connect_requested.connect(self._connect)
        self.bar.disconnect_requested.connect(lambda: host.send(p.Disconnect()))
        host.message.connect(self.on_message)
        host.crashed.connect(self._crashed)

    def _connect(self, address: str, name: str) -> None:
        # A password from the command line is for that first room, not wherever the bar points next.
        password, self.password = self.password, ""
        self.host.send(p.Connect(address, name, password))

    def _remember_players_dir(self, path: str) -> None:
        self.settings.players_dir = path
        settings.save(self.settings_path, self.settings)

    def _show_bot(self, visible: bool) -> None:
        if visible:
            self.tabifyDockWidget(self.docks["Checks"], self.docks["Bot"])
            self.docks["Bot"].raise_()

    def console_input(self, text: str) -> None:
        route = route_console_input(text, self.bot.running)
        if route.target == "session":
            self.host.send(p.Input(route.text))
        elif route.target == "bot":
            self.bot_host.send(p.BotAdmin(route.text))
        elif route.notice:
            self.console.append(p.Printed([{"text": route.notice, "color": "orange"}], "notice"))

    def on_bot_message(self, message: p.Message) -> None:
        self.bot.apply(message)
        if isinstance(message, p.BotAdminOutput):
            self.console.append(p.Printed([{"text": message.text}], "admin"))

    def _bot_crashed(self, message: str) -> None:
        self.bot.apply(p.BotStatus(False, "Bot process stopped; restart it to resume."))
        self.bot.log.appendPlainText(message)

    def add_pane(self, name: str, widget: QWidget, *, hidden: bool = False) -> None:
        if name in self.docks:
            self.docks[name].setWidget(widget)
            return
        dock = QDockWidget(name, self)
        dock.setObjectName(name)
        dock.setWidget(widget)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, dock)
        self.docks[name] = dock
        self.view_menu.addAction(dock.toggleViewAction())
        if hidden:
            dock.hide()

    def _restore(self) -> None:
        raw = read_json(self.state_path, {})
        try:
            self.restoreGeometry(base64.b64decode(raw.get("geometry", "")))
            self.restoreState(base64.b64decode(raw.get("state", "")), STATE_VERSION)
            self.checks.sort_by.setCurrentText(raw.get("checks_sort", "Apworld"))
            self.checks.hide_excluded.setChecked(bool(raw.get("hide_excluded", False)))
        except (ValueError, TypeError, AttributeError):
            pass

    def on_message(self, message: p.Message) -> None:
        if isinstance(message, p.SnapshotMsg):
            self.checks.apply(message)
            self.strip.apply(message)
        elif isinstance(message, p.Names):
            self.console.line.set_names(message)
        elif isinstance(message, p.Hints):
            self.hints.apply(message)
        elif isinstance(message, p.Printed):
            self.console.append(message)
        elif isinstance(message, p.Status):
            self.bar.set_connected(message.state in ("connected", "connecting"))
            self.statusBar().showMessage(message.message)
        elif isinstance(message, p.Connected):
            self.checks.apply(p.SnapshotMsg([], {}, "no", "unavailable"))
            self.hints.apply(p.Hints([]))
            self.strip.clear()
            self.console.line.set_names(p.Names([], [], [], []))
            self.settings.last_address, self.settings.last_name = (
                message.address,
                message.name,
            )
            self.bar.address.setText(message.address)
            self.bar.name.setText(message.name)
            if not self.bot.running:
                self.bot.address.setText(message.address)
                self.bot.admin_slot.setText(message.name)
            settings.save(self.settings_path, self.settings)
        elif isinstance(message, p.PasswordRequired):
            password, ok = QInputDialog.getText(self, "Room password", "Password:", QLineEdit.EchoMode.Password)
            if ok:
                self.host.send(p.SubmitPassword(password))
            else:
                self.host.send(p.Disconnect())
        elif isinstance(message, p.UnapprovedVersion):
            answer = QMessageBox.question(
                self, "Unrecognized Archipelago version",
                f"Archipelago {message.version} isn't in this tracker's list of verified downloads. "
                f"Its source archive from GitHub has SHA-256 {message.sha256}. Only continue if you trust that release.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer == QMessageBox.StandardButton.Yes:
                self.settings.approved_versions[message.version] = message.sha256
                settings.save(self.settings_path, self.settings)
                self.host.stop()
                self.host.start()
            else:
                self.statusBar().showMessage(f"Archipelago {message.version} was not approved.")
        elif isinstance(message, p.Problem):
            self.statusBar().showMessage(message.message)
            self.console.append(p.Printed([{"text": message.message, "color": "red"}], "problem"))

    def _crashed(self, message: str) -> None:
        self.bar.set_connected(False)
        self.statusBar().showMessage(message)

    def ensure_configured(self) -> bool:
        try:
            if not self.settings.archipelago_dir:
                raise InstallError("Choose an Archipelago folder.")
            read_version(Path(self.settings.archipelago_dir))
        except InstallError:
            return self.configure(restart=False)
        return True

    def configure(self, *, restart: bool = True) -> bool:
        dialog = SettingsDialog(self, self.settings.archipelago_dir, self.settings.players_dir)
        if not dialog.exec():
            return False
        self.settings.archipelago_dir = dialog.archipelago_dir()
        self.settings.players_dir = dialog.players_dir()
        settings.save(self.settings_path, self.settings)
        if restart:
            self.bot_host.stop()
            self.host.stop()
            self.host.start()
        self.bot.players_dir.setText(self.settings.players_dir)
        self.statusBar().showMessage("Settings saved; reconnect to load worlds and YAMLs.")
        return True

    def closeEvent(self, event: QCloseEvent) -> None:
        atomic_json(
            self.state_path,
            {
                "geometry": bytes(self.saveGeometry().toBase64().data()).decode(),
                "state": bytes(self.saveState(STATE_VERSION).toBase64().data()).decode(),
                "checks_sort": self.checks.sort_by.currentText(),
                "hide_excluded": self.checks.hide_excluded.isChecked(),
            },
        )
        self.bot_host.stop()
        self.host.stop()
        super().closeEvent(event)
