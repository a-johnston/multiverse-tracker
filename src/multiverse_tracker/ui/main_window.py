import base64
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QMainWindow, QDockWidget, QWidget, QLabel, QInputDialog, QLineEdit,
                               QDialog, QFormLayout, QDialogButtonBox, QToolBar)
from multiverse_tracker import settings
from multiverse_tracker.storage import atomic_json, read_json
from multiverse_tracker.session import protocol as p
from multiverse_tracker.ui.connection_bar import ConnectionBar

STATE_VERSION = 1


class MainWindow(QMainWindow):
    def __init__(self, host, settings_path: Path):
        super().__init__()
        self.host = host; self.settings_path = Path(settings_path)
        self.settings = settings.load(self.settings_path)
        self.state_path = self.settings_path.with_name('ui_state.json')
        self.setWindowTitle('Multiverse Tracker'); self.resize(1000, 700)
        self.setDockNestingEnabled(True)
        self.setDockOptions(self.dockOptions() & ~QMainWindow.DockOption.AnimatedDocks)
        center = QWidget(); center.setMaximumHeight(0); self.setCentralWidget(center)
        self.bar = ConnectionBar()
        toolbar = QToolBar('Connection', self); toolbar.setObjectName('Connection')
        toolbar.setMovable(False); toolbar.addWidget(self.bar); self.addToolBar(toolbar)
        self.bar.address.setText(self.settings.last_address); self.bar.name.setText(self.settings.last_name)
        self.password = ''
        self.docks = {}; self.view_menu = self.menuBar().addMenu('View')
        for name in ('Checks', 'Hints', 'Console'): self.add_pane(name, QLabel(f'{name}: connect to a slot'))
        self.tabifyDockWidget(self.docks['Checks'], self.docks['Hints'])
        self.tabifyDockWidget(self.docks['Checks'], self.docks['Console'])
        self.docks['Checks'].raise_()
        self.menuBar().addAction('Settings…', self.configure)
        self._restore()
        self.bar.connect_requested.connect(lambda address, name: host.send(p.Connect(address, name, self.password)))
        self.bar.disconnect_requested.connect(lambda: host.send(p.Disconnect()))
        host.message.connect(self.on_message)
        host.crashed.connect(self._crashed)

    def add_pane(self, name, widget, *, hidden=False):
        if name in self.docks:
            self.docks[name].setWidget(widget); return
        dock = QDockWidget(name, self); dock.setObjectName(name); dock.setWidget(widget)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, dock)
        self.docks[name] = dock; self.view_menu.addAction(dock.toggleViewAction())
        if hidden: dock.hide()

    def _restore(self):
        raw = read_json(self.state_path, {})
        try:
            self.restoreGeometry(base64.b64decode(raw.get('geometry', '')))
            self.restoreState(base64.b64decode(raw.get('state', '')), STATE_VERSION)
        except (ValueError, TypeError, AttributeError): pass

    def on_message(self, message):
        if isinstance(message, p.Status):
            self.bar.set_connected(message.state in ('connected', 'connecting'))
            self.statusBar().showMessage(message.message)
        elif isinstance(message, p.Connected):
            self.settings.last_address, self.settings.last_name = message.address, message.name
            self.bar.address.setText(message.address); self.bar.name.setText(message.name)
            settings.save(self.settings_path, self.settings)
        elif isinstance(message, p.PasswordRequired):
            password, ok = QInputDialog.getText(self, 'Room password', 'Password:', QLineEdit.EchoMode.Password)
            if ok: self.host.send(p.SubmitPassword(password))
            else: self.host.send(p.Disconnect())
        elif isinstance(message, p.Problem):
            self.statusBar().showMessage(message.message)

    def _crashed(self, message):
        self.bar.set_connected(False); self.statusBar().showMessage(message)

    def configure(self):
        dialog = QDialog(self); dialog.setWindowTitle('Settings')
        layout = QFormLayout(dialog)
        worlds = QLineEdit(';'.join(self.settings.worlds_dirs)); players = QLineEdit(self.settings.players_dir)
        layout.addRow('World folders (separated by ;)', worlds); layout.addRow('Players YAML folder', players)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept); buttons.rejected.connect(dialog.reject); layout.addRow(buttons)
        if dialog.exec():
            self.settings.worlds_dirs = [value.strip() for value in worlds.text().split(';') if value.strip()]
            self.settings.players_dir = players.text().strip(); settings.save(self.settings_path, self.settings)
            self.host.stop(); self.host.start()
            self.statusBar().showMessage('Settings saved; reconnect to load worlds and YAMLs.')

    def closeEvent(self, event):
        atomic_json(self.state_path, {'geometry': bytes(self.saveGeometry().toBase64()).decode(),
                                    'state': bytes(self.saveState(STATE_VERSION).toBase64()).decode()})
        self.host.stop(); super().closeEvent(event)
