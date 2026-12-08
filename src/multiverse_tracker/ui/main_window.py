import base64
from collections.abc import Mapping
from pathlib import Path
from typing import Any, cast

from PySide6.QtCore import QByteArray, QObject, Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QCloseEvent, QKeyEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDockWidget,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProxyStyle,
    QStyle,
    QStyleOption,
    QTabBar,
    QToolBar,
    QToolButton,
    QWidget,
)

from multiverse_tracker import settings, theme
from multiverse_tracker.ap.install import InstallError, resolve_runtime
from multiverse_tracker.session import protocol as p
from multiverse_tracker.storage import atomic_json, read_json
from multiverse_tracker.theme import Appearance
from multiverse_tracker.ui import theme as ui_theme
from multiverse_tracker.ui.checks_pane import ChecksPane
from multiverse_tracker.ui.connection_bar import ConnectionBar
from multiverse_tracker.ui.console_pane import ConsolePane
from multiverse_tracker.ui.hints_pane import HintsPane
from multiverse_tracker.ui.players_pane import PlayersPane
from multiverse_tracker.ui.session_host import ProcessHost
from multiverse_tracker.ui.settings_dialog import SettingsDialog
from multiverse_tracker.ui.status_strip import StatusStrip

STATE_VERSION = 3


def _app() -> QApplication:
    return cast("QApplication", QApplication.instance())


def _encode(data: QByteArray) -> str:
    return bytes(data.toBase64().data()).decode()


def _decode(value: object) -> bytes:
    try:
        return base64.b64decode(value, validate=True) if isinstance(value, str) else b""
    except ValueError:
        return b""


def _read_layouts(path: Path) -> dict[str, dict[str, str]]:
    raw = read_json(path, {})
    layouts = raw.get("layouts") if isinstance(raw, dict) else None
    if not isinstance(layouts, dict):
        return {}
    return {name: layout for name, layout in layouts.items() if isinstance(name, str) and isinstance(layout, dict)}


class PaneDock(QDockWidget):
    def keyPressEvent(self, event: QKeyEvent) -> None:
        # A floating pane is its own window, so an unhandled Escape won't reach MainWindow.
        if (
            self.isFloating()
            and event.key() == Qt.Key.Key_Escape
            and event.modifiers() == Qt.KeyboardModifier.NoModifier
            and (owner := self.parentWidget()) is not None
        ):
            owner.activateWindow()
            owner.setFocus(Qt.FocusReason.ShortcutFocusReason)
            event.accept()
            return
        super().keyPressEvent(event)


class _DockStyle(QProxyStyle):
    def pixelMetric(self, metric: QStyle.PixelMetric, option: QStyleOption | None = None, widget: QWidget | None = None) -> int:
        # Qt uses overlay widgets only for one-pixel separators. A wider hit area
        # keeps the separator in the window's paint layer, behind the chrome.
        if metric == QStyle.PixelMetric.PM_DockWidgetSeparatorExtent:
            return 4
        return super().pixelMetric(metric, option, widget)


class MainWindow(QMainWindow):
    def __init__(self, host: ProcessHost, settings_path: Path) -> None:
        super().__init__()
        self.host = host
        self.settings_path = Path(settings_path)
        self.settings = settings.load(self.settings_path)
        self.state_path = self.settings_path.with_name("ui_state.json")
        self.layouts_path = self.settings_path.with_name("layouts.json")
        self.layouts = _read_layouts(self.layouts_path)  # Saved layouts by name, as layout_state() makes them.
        # Before any widget is built, so tables measure with the chosen font.
        self._appearance = self.settings.appearance  # What's on screen, which a Settings preview can change.
        self._applying_appearance = False
        ui_theme.apply(_app(), self._appearance)
        self._scheme_connection = QApplication.styleHints().colorSchemeChanged.connect(self._color_scheme_changed)
        self.setWindowTitle("Multiverse Tracker")
        self.resize(1000, 700)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setDockNestingEnabled(True)
        self.setDockOptions(self.dockOptions() & ~QMainWindow.DockOption.AnimatedDocks)
        # Leave the window dock-only: a zero-height central widget still gets two separators.
        if self.style().pixelMetric(QStyle.PixelMetric.PM_DockWidgetSeparatorExtent, None, self) == 1:
            dock_style = _DockStyle(self.style().name())
            dock_style.setParent(self)
            self.setStyle(dock_style)
        self.bar = ConnectionBar()
        toolbar = QToolBar("Connection", self)
        toolbar.setAutoFillBackground(True)
        toolbar.setObjectName("Connection")
        toolbar.setMovable(False)
        toolbar.addWidget(self.bar)
        self.addToolBar(toolbar)
        self.bar.address.setText(self.settings.last_address)
        self.bar.name.setText(self.settings.last_name)
        self.docks: dict[str, QDockWidget] = {}
        self._room_connected = False
        self._admin_dialog: QInputDialog | None = None
        self._setup_top_bar()
        self.checks, self.hints, self.console = ChecksPane(), HintsPane(), ConsolePane()
        self.players = PlayersPane()
        self._update_search_options()
        self.strip = StatusStrip()
        # With no central widget Qt may still paint an outer separator behind the chrome.
        self.statusBar().setAutoFillBackground(True)
        self.statusBar().setCursor(Qt.CursorShape.ArrowCursor)
        self.statusBar().addPermanentWidget(self.strip)
        self.ap_version = QLabel()
        self.ap_version.setTextFormat(Qt.TextFormat.PlainText)
        self.statusBar().addPermanentWidget(self.ap_version)
        for name, pane in [("Checks", self.checks), ("Hints", self.hints), ("Console", self.console), ("Players", self.players)]:
            self.add_pane(name, pane)
        self._add_theme_menu()
        self.checks.ignore_requested.connect(lambda code: host.send(p.Ignore(code)))
        self.checks.explain_requested.connect(lambda name: host.send(p.Input("/explain " + name)))
        self.hints.status_changed.connect(lambda player, location, status: host.send(p.SetHintStatus(player, location, status)))
        self.players.hint_requested.connect(lambda name: host.send(p.HintNextBest(name)))
        self.players.assign_requested.connect(lambda name, yaml_name: host.send(p.AssignYaml(name, yaml_name)))
        self.players.slot_data_command.connect(host.send)
        self.console.submitted.connect(self.console_input)
        for name in ("Hints", "Console", "Players"):
            self.tabifyDockWidget(self.docks["Checks"], self.docks[name])
        self.docks["Checks"].raise_()
        # The window's position isn't part of the default, so a reset leaves the window where it is.
        self._default_layout = {key: value for key, value in self.layout_state().items() if key != "geometry"}
        self._restore()
        # Closing the Players tab (View menu or its close button) switches the feature off in the session:
        # no tracker API polling and no logic for other players. Tabbing away from it doesn't.
        self._players_sent = True  # The session starts enabled.
        self.docks["Players"].toggleViewAction().toggled.connect(self._players_toggled)
        self.bar.connect_requested.connect(self._connect)
        self.bar.disconnect_requested.connect(lambda: host.send(p.Disconnect()))
        host.message.connect(self.on_message)
        host.crashed.connect(self._crashed)
        self.setFocus()  # Start with no child focused so the filter shortcuts are available.

    def focusNextPrevChild(self, forward: bool) -> bool:
        pane_stops: dict[str, tuple[QWidget, ...]] = {
            "Checks": (self.checks.filter, self.checks.hide_out_of_logic, self.checks.hide_excluded, self.checks.view),
            "Hints": (self.hints.filter, self.hints.hide_found, self.hints.view),
            "Players": (self.players.view,),
            "Console": (self.console.line,),
        }
        sections: list[tuple[QWidget, tuple[QWidget, ...]]] = [(self.docks[name], stops) for name, stops in pane_stops.items()]
        sections.extend(
            (tabs, (tabs,))
            for tabs in self.findChildren(QTabBar, options=Qt.FindChildOption.FindDirectChildrenOnly)
            if tabs.count() > 1
        )
        candidates: list[QWidget] = [self.bar.address, self.bar.name, self.bar.password, self.bar.button]
        for section, stops in sorted(sections, key=lambda pair: (pair[0].y(), pair[0].x())):
            candidates.extend(stops)

        # Keep secondary controls keyboard-accessible, after the main workflow.
        widget = self.nextInFocusChain()
        while widget is not None and widget is not self:
            candidates.append(widget)
            widget = widget.nextInFocusChain()
        order = [
            widget
            for widget in dict.fromkeys(candidates)
            if widget.window() is self
            and widget.isEnabled()
            and widget.focusPolicy() & Qt.FocusPolicy.TabFocus
            # Qt can leave inactive dock tabs marked visible but positioned outside the window.
            and not widget.visibleRegion().isEmpty()
        ]
        if not order:
            return super().focusNextPrevChild(forward)
        current = self.focusWidget()
        if current in order:
            target = order[(order.index(current) + (1 if forward else -1)) % len(order)]
        else:
            target = order[0 if forward else -1]
        target.setFocus(Qt.FocusReason.TabFocusReason if forward else Qt.FocusReason.BacktabFocusReason)
        return True

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if (
            key == Qt.Key.Key_Escape
            and event.modifiers() == Qt.KeyboardModifier.NoModifier
            and self.focusWidget() not in (None, self)
        ):
            self.setFocus(Qt.FocusReason.ShortcutFocusReason)
            event.accept()
            return
        if (
            self.focusWidget() in (None, self)
            and event.modifiers() == Qt.KeyboardModifier.NoModifier
            and key in (Qt.Key.Key_C, Qt.Key.Key_H)
        ):
            name, pane = ("Checks", self.checks) if key == Qt.Key.Key_C else ("Hints", self.hints)
            dock = self.docks[name]
            dock.show()
            dock.raise_()
            if dock.isFloating():
                dock.activateWindow()
            pane.filter.setFocus(Qt.FocusReason.ShortcutFocusReason)
            event.accept()
            return
        super().keyPressEvent(event)

    def _setup_top_bar(self) -> None:
        top = QWidget(self)
        layout = QHBoxLayout(top)
        layout.setContentsMargins(6, 2, 6, 2)

        view = QToolButton(top)
        view.setText("&View")
        self.view_menu = QMenu(view)
        view.setMenu(self.view_menu)
        view.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        layouts = QToolButton(top)
        layouts.setText("&Layout")
        self.layout_menu = QMenu(layouts)
        self.delete_layout_menu = QMenu("Delete layout", self.layout_menu)
        self.layout_menu.aboutToShow.connect(self._fill_layout_menu)
        layouts.setMenu(self.layout_menu)
        layouts.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.admin_login = QToolButton(top)
        self.admin_login.setText("&Admin login")
        self.admin_login.setEnabled(False)
        self.admin_login.clicked.connect(self._open_admin_login)
        settings_button = QToolButton(top)
        settings_button.setText("&Settings")
        settings_button.clicked.connect(self.configure)
        # Qt maps Ctrl in a key sequence to Command on macOS.
        settings_key = QKeySequence("Ctrl+,")
        settings_shortcut = QShortcut(settings_key, self)
        settings_shortcut.setAutoRepeat(False)
        settings_shortcut.activated.connect(settings_button.click)
        settings_button.setToolTip(f"Settings ({settings_key.toString(QKeySequence.SequenceFormat.NativeText)})")
        for button in (view, layouts, self.admin_login, settings_button):
            button.setAutoRaise(True)
        layout.addWidget(view)
        layout.addWidget(layouts)
        layout.addStretch()
        layout.addWidget(self.admin_login)
        layout.addWidget(settings_button)
        self.setMenuWidget(top)

    def _open_admin_login(self) -> None:
        if not self.admin_login.isEnabled() or self._admin_dialog is not None:
            return
        dialog = QInputDialog(self)
        dialog.setWindowTitle("Admin login")
        dialog.setLabelText("Room admin password:")
        dialog.setTextEchoMode(QLineEdit.EchoMode.Password)
        dialog.setOkButtonText("Log in")
        self._admin_dialog = dialog

        def finished(result: int) -> None:
            self._admin_dialog = None
            password = dialog.textValue()
            dialog.setTextValue("")
            dialog.deleteLater()
            if result == QDialog.DialogCode.Accepted and password and self.admin_login.isEnabled():
                self.host.send(p.Input("!admin login " + password))

        dialog.finished.connect(finished)
        dialog.open()

    def _update_admin_login(self) -> None:
        self.admin_login.setText("Admin logged in" if self.players.admin else "&Admin login")
        self.admin_login.setEnabled(self._room_connected and not self.players.admin)
        if not self.admin_login.isEnabled() and self._admin_dialog is not None:
            self._admin_dialog.reject()

    def _set_room_connected(self, connected: bool) -> None:
        self._room_connected = connected
        if not connected and self.players.admin:
            self.players.apply(p.AdminState(False))
        self._update_admin_login()

    def players_enabled(self) -> bool:
        return self.docks["Players"].toggleViewAction().isChecked()

    def _players_toggled(self, on: bool) -> None:
        # Showing the window also checks the action once; only real changes reach the session.
        if on != self._players_sent:
            if not on:
                self.players.close_slot_data()
            self._players_sent = on
            self.host.send(p.SetPlayersEnabled(on))

    def _connect(self, address: str, name: str, password: str) -> None:
        # Sent first every time, so a restarted session process starts in the right state.
        self._players_sent = self.players_enabled()
        self.host.send(p.SetPlayersEnabled(self._players_sent))
        self.host.send(p.Connect(address, name, password))

    def console_input(self, text: str) -> None:
        self.host.send(p.Input(text))

    def add_pane(self, name: str, widget: QWidget) -> None:
        dock = PaneDock(name, self)
        dock.setObjectName(name)
        dock.setWidget(widget)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, dock)
        self.docks[name] = dock
        self.view_menu.addAction(dock.toggleViewAction())

    def _restore(self) -> None:
        raw = read_json(self.state_path, {})
        raw = raw if isinstance(raw, dict) else {}
        self.apply_layout(raw)
        self.checks.hide_excluded.setChecked(bool(raw.get("hide_excluded", False)))
        self.checks.hide_out_of_logic.setChecked(bool(raw.get("hide_out_of_logic", True)))
        self.hints.hide_found.setChecked(bool(raw.get("hide_found", False)))

    def layout_state(self) -> dict[str, str]:
        """The window, its panes and the Checks and Hints columns, as a layout preset or ui_state.json saves them."""
        return {
            "geometry": _encode(self.saveGeometry()),
            "state": _encode(self.saveState(STATE_VERSION)),
            "checks_header": _encode(self.checks.view.horizontalHeader().saveState()),
            "hints_header": _encode(self.hints.view.horizontalHeader().saveState()),
        }

    def apply_layout(self, layout: Mapping[str, Any]) -> bool:
        """Restore what a layout has; anything it lacks is left alone. False when its panes couldn't be restored."""
        if geometry := _decode(layout.get("geometry")):
            self.restoreGeometry(geometry)
        restored = self.restoreState(_decode(layout.get("state")), STATE_VERSION)
        for name, pane in (("checks", self.checks), ("hints", self.hints)):
            header = pane.view.horizontalHeader()
            pane.view.restore_header(_decode(layout.get(name + "_header")))
            pane.model.set_tiebreak([header.logicalIndex(i) for i in range(header.count())])
            pane.view.sortByColumn(header.sortIndicatorSection(), header.sortIndicatorOrder())
        self.hints.view.horizontalHeader().setSortIndicatorShown(True)  # the filter text itself isn't saved
        return restored

    def _fill_layout_menu(self) -> None:
        menu, delete = self.layout_menu, self.delete_layout_menu
        menu.clear()
        delete.clear()
        names = sorted(self.layouts, key=str.casefold)
        for name in names:
            menu.addAction(name).triggered.connect(lambda _=False, name=name: self.load_layout(name))
            delete.addAction(name).triggered.connect(lambda _=False, name=name: self.delete_layout(name))
        if names:
            menu.addSeparator()
        menu.addAction("Save layout as…").triggered.connect(self.save_layout_as)
        menu.addMenu(delete)
        delete.setEnabled(bool(names))
        menu.addSeparator()
        menu.addAction("Reset to default layout").triggered.connect(self.reset_layout)

    def load_layout(self, name: str) -> None:
        if name in self.layouts and not self.apply_layout(self.layouts[name]):
            self.statusBar().showMessage(f"The panes of layout “{name}” couldn't be restored.")

    def save_layout_as(self) -> None:
        name, ok = QInputDialog.getText(self, "Save layout", "Layout name:")
        name = name.strip()
        if not ok or not name:
            return
        if name in self.layouts:
            answer = QMessageBox.question(self, "Replace layout", f"Replace the saved layout “{name}”?")
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.layouts[name] = self.layout_state()
        self._write_layouts()
        self.statusBar().showMessage(f"Layout “{name}” saved.")

    def delete_layout(self, name: str) -> None:
        if QMessageBox.question(self, "Delete layout", f"Delete the saved layout “{name}”?") == QMessageBox.StandardButton.Yes:
            self.layouts.pop(name, None)
            self._write_layouts()

    def reset_layout(self) -> None:
        self.apply_layout(self._default_layout)
        for pane in (self.checks, self.hints):
            pane.view.fit_columns()

    def _write_layouts(self) -> None:
        atomic_json(self.layouts_path, {"layouts": self.layouts})

    def _add_theme_menu(self) -> None:
        self.view_menu.addSeparator()
        menu = self.view_menu.addMenu("Theme")
        group = QActionGroup(menu)
        self.theme_actions: dict[str, QAction] = {}
        for mode, label in theme.MODES.items():
            action = QAction(label, group)
            action.setCheckable(True)
            action.triggered.connect(lambda _=False, mode=mode: self.set_theme(mode))
            menu.addAction(action)
            self.theme_actions[mode] = action
        self.theme_actions[self._appearance.theme].setChecked(True)
        menu.addSeparator()
        menu.addAction("Customize…").triggered.connect(lambda: self.configure(appearance=True))

    def set_theme(self, mode: str) -> None:
        self.settings.theme = mode
        settings.save(self.settings_path, self.settings)
        self._apply_appearance(self.settings.appearance)

    def _apply_appearance(self, appearance: Appearance) -> None:
        self._appearance = appearance
        self._applying_appearance = True
        try:
            ui_theme.apply(_app(), appearance)
        finally:
            self._applying_appearance = False
        self.theme_actions[appearance.theme].setChecked(True)
        self.console.recolor()
        for view in (self.checks.view, self.hints.view, self.players.view):
            view.viewport().update()  # Status colors can change without the palette changing.

    def _color_scheme_changed(self) -> None:
        if self._appearance.theme == "system" and not self._applying_appearance:
            self._apply_appearance(self._appearance)

    def on_message(self, message: p.Message) -> None:
        if isinstance(message, p.SnapshotMsg):
            self.checks.apply(message)
            self.strip.apply(message)
        elif isinstance(message, p.Names):
            self.console.line.set_names(message)
        elif isinstance(message, p.Hints):
            self.hints.apply(message)
        elif isinstance(message, p.Players):
            self.players.apply(message)
        elif isinstance(message, p.AdminState):
            self.players.apply(message)
            self._update_admin_login()
        elif isinstance(message, (p.SlotData, p.SlotDataPreview)):
            self.players.apply_slot_data(message)
        elif isinstance(message, p.Printed):
            self.console.append(message)
        elif isinstance(message, p.RuntimeInfo):
            self.ap_version.setText(f"AP {message.archipelago_version}")
            self.ap_version.setToolTip("")
            self.statusBar().clearMessage()
        elif isinstance(message, p.Status):
            self.bar.set_connected(message.state in ("connected", "connecting"))
            if message.state != "connected":
                self._set_room_connected(False)
                self.players.close_slot_data()
                self.ap_version.setToolTip("")
                self.hints.disable_priority_editing()
            self.statusBar().showMessage(message.message)
        elif isinstance(message, p.Connected):
            self._set_room_connected(True)
            self.players.close_slot_data()
            versions = [self.ap_version.text() + " (local runtime)"] if self.ap_version.text() else []
            if message.server_version:
                versions.append(f"Server: AP {message.server_version}")
            if message.generator_version:
                versions.append(f"Seed generator: AP {message.generator_version}")
            self.ap_version.setToolTip("\n".join(versions))
            self.checks.apply(p.SnapshotMsg([], {}, "no", logic_available=False))
            self.hints.apply(p.Hints([]))
            self.strip.clear()
            self.console.line.set_names(p.Names([], [], [], []))
            self.settings.last_address, self.settings.last_name = message.address, message.name
            self.bar.address.setText(message.address)
            self.bar.name.setText(message.name)
            settings.save(self.settings_path, self.settings)
        elif isinstance(message, p.UnapprovedVersion):
            answer = QMessageBox.question(
                self,
                "Unrecognized Archipelago version",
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
            if message.kind == "race_mode":
                self.players.close_slot_data()
            self.statusBar().showMessage(message.message)
            self.console.append(p.Printed([{"text": message.message, "color": "red"}], "problem"))
            if message.kind == "archipelago_folder":
                # The session stopped for good; let the user pick a working folder.
                QTimer.singleShot(0, lambda: self.configure(restart=True))

    def _crashed(self, message: str) -> None:
        self.players.close_slot_data()
        self.ap_version.clear()
        self.ap_version.setToolTip("")
        self.bar.set_connected(False)
        self.hints.disable_priority_editing()
        self._set_room_connected(False)
        self.statusBar().showMessage(message)

    def ensure_configured(self) -> bool:
        try:
            resolve_runtime(self.settings.archipelago_dir, self.settings.archipelago_release)
        except InstallError:
            return self.configure(restart=False)
        return True

    def _update_search_options(self) -> None:
        options = self.settings.search_options
        self.checks.model.set_search_options(options)
        self.hints.model.set_search_options(options)
        self.console.line.set_search_options(options)
        self.players.set_search_options(options)

    def configure(self, *, restart: bool | None = None, appearance: bool = False) -> bool:
        """Open Settings, at Appearance if asked. Appearance changes show as they're made and are undone on Cancel."""
        s, saved = self.settings, self.settings.appearance
        dialog = SettingsDialog(self, s.archipelago_dir, s.players_dir, s.search_options, saved, release=s.archipelago_release)
        if appearance:
            dialog.show_appearance()
        dialog.appearance_changed.connect(self._apply_appearance)
        accepted = dialog.exec()
        if (final := dialog.appearance() if accepted else saved) != self._appearance:
            self._apply_appearance(final)
        if not accepted:
            return False
        runtime = dialog.archipelago_dir(), dialog.players_dir(), dialog.archipelago_release()
        runtime_changed = runtime != (s.archipelago_dir, s.players_dir, s.archipelago_release)
        s.archipelago_dir, s.players_dir, s.archipelago_release = runtime
        self.settings.search_options = dialog.search_options()
        self.settings.appearance = dialog.appearance()
        settings.save(self.settings_path, self.settings)
        self._update_search_options()
        should_restart = runtime_changed if restart is None else restart
        if should_restart:
            self._set_room_connected(False)
            self.ap_version.clear()
            self.ap_version.setToolTip("")
            self.host.stop()
            self.host.start()
            self.statusBar().showMessage("Settings saved; reconnect to load worlds and YAMLs.")
        else:
            self.statusBar().showMessage("Settings saved.")
        return True

    def closeEvent(self, event: QCloseEvent) -> None:
        atomic_json(
            self.state_path,
            self.layout_state()
            | {
                "hide_excluded": self.checks.hide_excluded.isChecked(),
                "hide_out_of_logic": self.checks.hide_out_of_logic.isChecked(),
                "hide_found": self.hints.hide_found.isChecked(),
            },
        )
        if self._scheme_connection is not None:  # A closed window no longer restyles the app.
            QObject.disconnect(self._scheme_connection)
            self._scheme_connection = None
        self._set_room_connected(False)
        self.host.stop()
        super().closeEvent(event)
