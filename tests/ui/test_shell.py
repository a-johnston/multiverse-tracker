import pytest
from PySide6.QtCore import QObject, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QInputDialog,
    QLineEdit,
    QMessageBox,
    QStyle,
    QTabBar,
    QToolBar,
    QToolButton,
)

from multiverse_tracker import cli
from multiverse_tracker.session import protocol as p
from multiverse_tracker.ui.connection_bar import ConnectionBar
from multiverse_tracker.ui.main_window import MainWindow


class Host(QObject):
    message = Signal(object)
    crashed = Signal(str)

    def __init__(self):
        super().__init__()
        self.sent = []
        self.stopped = False
        self.starts = 0

    def send(self, msg: p.Message) -> None:
        self.sent.append(msg)

    def start(self) -> None:
        self.starts += 1

    def stop(self) -> None:
        self.stopped = True


def test_docks_have_one_separator_between_areas_and_no_handle_over_toolbar(qtbot, tmp_path):
    window = MainWindow(Host(), tmp_path / "s.json")
    qtbot.addWidget(window)
    window.show()
    bottom = window.docks["Checks"]
    toolbar = window.findChild(QToolBar, "Connection")
    assert toolbar is not None
    qtbot.waitUntil(lambda: bottom.y() == toolbar.geometry().bottom() + 1)
    assert window.childAt(toolbar.geometry().bottomRight()) is toolbar

    top = window.docks["Hints"]
    window.addDockWidget(Qt.DockWidgetArea.TopDockWidgetArea, top)
    bottom.raise_()
    top.raise_()
    extent = window.style().pixelMetric(QStyle.PixelMetric.PM_DockWidgetSeparatorExtent, None, window)
    qtbot.waitUntil(lambda: bottom.y() - top.geometry().bottom() - 1 == extent)
    divider = QPoint(bottom.geometry().center().x(), bottom.y() - max(1, extent // 2))
    assert window.isSeparator(divider)
    old_y = bottom.y()
    target = divider + QPoint(0, 30)
    qtbot.mousePress(window, Qt.MouseButton.LeftButton, pos=divider)
    try:
        qtbot.mouseMove(window, target)
        qtbot.waitUntil(lambda: bottom.y() > old_y)
    finally:
        qtbot.mouseRelease(window, Qt.MouseButton.LeftButton, pos=target)


def test_tabs_layout_settings_and_close(qtbot, tmp_path):
    host = Host()
    window = MainWindow(host, tmp_path / "s.json")
    qtbot.addWidget(window)
    assert set(window.tabifiedDockWidgets(window.docks["Checks"])) == {
        window.docks["Hints"],
        window.docks["Console"],
        window.docks["Players"],
    }
    window.splitDockWidget(window.docks["Checks"], window.docks["Console"], Qt.Orientation.Vertical)
    host.message.emit(p.Connected("localhost:1234", "Alice", "Game", 1, 0, "seed"))
    window.close()
    assert host.stopped
    again = MainWindow(Host(), tmp_path / "s.json")
    qtbot.addWidget(again)
    assert again.docks["Console"] not in again.tabifiedDockWidgets(again.docks["Checks"])
    assert again.bar.name.text() == "Alice" and again.bar.address.text() == "localhost:1234"


def test_filter_shortcuts_focus_the_corresponding_dock(qtbot, tmp_path):
    window = MainWindow(Host(), tmp_path / "s.json")
    qtbot.addWidget(window)
    window.show()
    window.activateWindow()
    qtbot.waitUntil(window.hasFocus)
    assert window.docks["Hints"].visibleRegion().isEmpty()

    qtbot.keyClick(window, Qt.Key.Key_H, Qt.KeyboardModifier.ControlModifier)
    assert window.hasFocus()

    qtbot.keyClick(window, Qt.Key.Key_H)
    assert window.hints.filter.hasFocus()
    assert not window.hints.filter.visibleRegion().isEmpty()
    assert not window.hints.filter.text()
    qtbot.keyClicks(window.hints.filter, "ch")
    assert window.hints.filter.text() == "ch"

    top = window.menuWidget()
    assert top is not None
    qtbot.mouseClick(top, Qt.MouseButton.LeftButton, pos=QPoint(top.width() // 2, top.height() // 2))
    assert window.hasFocus()
    assert window.hints.filter.text() == "ch"

    qtbot.keyClick(window, Qt.Key.Key_C)
    assert window.checks.filter.hasFocus()
    assert not window.checks.filter.visibleRegion().isEmpty()
    assert not window.checks.filter.text()
    qtbot.keyClicks(window.checks.filter, "tower")
    qtbot.keyClick(window.checks.filter, Qt.Key.Key_Escape)
    assert window.hasFocus()
    assert window.checks.filter.text() == "tower"
    qtbot.keyClick(window, Qt.Key.Key_H)
    assert window.hints.filter.hasFocus()


def test_filter_shortcuts_do_not_steal_focus(qtbot, tmp_path):
    window = MainWindow(Host(), tmp_path / "s.json")
    qtbot.addWidget(window)
    window.show()
    window.activateWindow()
    qtbot.waitUntil(window.isActiveWindow)

    address = window.bar.address
    address.setFocus()
    qtbot.keyClicks(address, "ch")
    assert address.hasFocus() and address.text() == "ch"

    checkbox = window.checks.hide_out_of_logic
    checkbox.setFocus()
    qtbot.keyClick(checkbox, Qt.Key.Key_H)
    assert checkbox.hasFocus()


def test_escape_from_a_floating_pane_restores_main_window_shortcuts(qtbot, tmp_path):
    window = MainWindow(Host(), tmp_path / "s.json")
    qtbot.addWidget(window)
    window.show()
    window.docks["Hints"].setFloating(True)
    window.activateWindow()
    qtbot.waitUntil(window.hasFocus)
    qtbot.keyClick(window, Qt.Key.Key_H)
    qtbot.waitUntil(window.hints.filter.hasFocus)

    qtbot.keyClick(window.hints.filter, Qt.Key.Key_Escape)
    qtbot.waitUntil(window.hasFocus)
    qtbot.keyClick(window, Qt.Key.Key_C)
    assert window.checks.filter.hasFocus()


def test_keyboard_navigation_through_stacked_panes(qtbot, tmp_path):
    window = MainWindow(Host(), tmp_path / "s.json")
    qtbot.addWidget(window)
    checks, hints, players, console = (window.docks[name] for name in ("Checks", "Hints", "Players", "Console"))
    for dock in (hints, players, console):
        window.removeDockWidget(dock)
    window.splitDockWidget(checks, hints, Qt.Orientation.Vertical)
    window.splitDockWidget(hints, players, Qt.Orientation.Vertical)
    window.tabifyDockWidget(players, console)
    for dock in (hints, players, console):
        dock.show()
    players.raise_()
    window.checks.apply(
        p.SnapshotMsg([{"id": i, "name": f"Check {i}", "region": "Region", "group": "default"} for i in range(2)], {}, "no")
    )
    window.show()
    window.activateWindow()
    qtbot.waitUntil(window.hasFocus)
    handle = window.windowHandle()
    order = [
        window.bar.address,
        window.bar.name,
        window.bar.password,
        window.bar.button,
        window.checks.filter,
        window.checks.hide_out_of_logic,
        window.checks.hide_excluded,
        window.checks.view,
        window.hints.filter,
        window.hints.hide_found,
        window.hints.view,
        window.players.view,
    ]
    for widget in order:
        qtbot.keyClick(handle, Qt.Key.Key_Tab)
        assert widget.hasFocus()
        if isinstance(widget, QCheckBox):
            initial = widget.isChecked()
            qtbot.keyClick(handle, Qt.Key.Key_Return)
            assert widget.isChecked() != initial
            qtbot.keyClick(handle, Qt.Key.Key_Space)
            assert widget.isChecked() == initial
            assert widget.hasFocus()
        if widget is window.checks.view:
            assert widget.currentIndex().row() == 0
            qtbot.keyClick(handle, Qt.Key.Key_Down)
            assert widget.currentIndex().row() == 1
            qtbot.keyClick(handle, Qt.Key.Key_Up)
            assert widget.currentIndex().row() == 0

    qtbot.keyClick(handle, Qt.Key.Key_Tab)
    tabs = QApplication.focusWidget()
    assert isinstance(tabs, QTabBar) and tabs.tabText(tabs.currentIndex()) == "Players"
    qtbot.keyClick(handle, Qt.Key.Key_Right)
    assert tabs.hasFocus() and tabs.tabText(tabs.currentIndex()) == "Console"
    qtbot.keyClick(handle, Qt.Key.Key_Tab, Qt.KeyboardModifier.ShiftModifier)
    assert window.console.line.hasFocus()
    qtbot.keyClick(handle, Qt.Key.Key_Tab)
    assert tabs.hasFocus()
    qtbot.keyClick(handle, Qt.Key.Key_Left)
    assert tabs.hasFocus() and tabs.tabText(tabs.currentIndex()) == "Players"

    for widget in reversed(order):
        qtbot.keyClick(handle, Qt.Key.Key_Tab, Qt.KeyboardModifier.ShiftModifier)
        assert widget.hasFocus()


def test_tab_skips_inactive_docks(qtbot, tmp_path):
    window = MainWindow(Host(), tmp_path / "s.json")
    qtbot.addWidget(window)
    window.show()
    window.activateWindow()
    qtbot.waitUntil(window.hasFocus)
    window.checks.view.setFocus()
    qtbot.keyClick(window.checks.view, Qt.Key.Key_Tab)
    tabs = QApplication.focusWidget()
    assert isinstance(tabs, QTabBar) and tabs.tabText(tabs.currentIndex()) == "Checks"
    qtbot.keyClick(tabs, Qt.Key.Key_Right)
    qtbot.keyClick(tabs, Qt.Key.Key_Tab, Qt.KeyboardModifier.ShiftModifier)
    assert window.hints.view.hasFocus()


def test_table_options_and_sort_persist(qtbot, tmp_path):
    window = MainWindow(Host(), tmp_path / "s.json")
    qtbot.addWidget(window)
    window.hints.view.horizontalHeader().moveSection(5, 1)
    window.checks.view.sortByColumn(2, Qt.SortOrder.DescendingOrder)
    window.checks.hide_out_of_logic.setChecked(False)
    window.hints.hide_found.setChecked(True)
    window.hints.filter.setText("finder:adam")
    window.close()
    again = MainWindow(Host(), tmp_path / "s.json")
    qtbot.addWidget(again)
    assert again.hints.view.horizontalHeader().logicalIndex(1) == 5
    assert again.hints.view.horizontalHeader().isSortIndicatorShown()
    assert not again.checks.hide_out_of_logic.isChecked() and again.hints.hide_found.isChecked()
    assert again.checks.model.sort_column == 2
    assert again.checks.model.sort_order == Qt.SortOrder.DescendingOrder


def test_footer_shows_runtime_and_connected_versions(qtbot, tmp_path):
    host = Host()
    window = MainWindow(host, tmp_path / "s.json")
    qtbot.addWidget(window)
    host.message.emit(p.Status("disconnected", "Preparing Archipelago"))
    assert window.statusBar().currentMessage() == "Preparing Archipelago"
    host.message.emit(p.RuntimeInfo("0.6.7"))
    assert window.ap_version.text() == "AP 0.6.7"
    assert not window.statusBar().currentMessage()
    host.message.emit(p.Connected("localhost:1234", "Alice", "Game", 1, 0, "seed", "0.6.8", "0.6.6"))
    host.message.emit(p.SnapshotMsg([], {}, "no", logic_available=False))
    assert "Server: AP 0.6.8" in window.ap_version.toolTip()
    assert "Seed generator: AP 0.6.6" in window.ap_version.toolTip()
    host.message.emit(p.Status("disconnected", "Disconnected"))
    assert window.ap_version.text() == "AP 0.6.7" and not window.ap_version.toolTip()


def test_top_bar_separates_view_from_dialog_buttons(qtbot, monkeypatch, tmp_path):
    from multiverse_tracker.ui.settings_dialog import SettingsDialog

    calls = []
    monkeypatch.setattr(SettingsDialog, "exec", lambda self: calls.append(self) or 0)
    window = MainWindow(Host(), tmp_path / "s.json")
    qtbot.addWidget(window)
    top = window.menuWidget()
    assert top is not None
    view, layout, admin, settings = top.findChildren(QToolButton)
    assert view.text() == "&View" and view.menu() is window.view_menu
    actions = view.menu().actions()
    assert actions[:4] == [dock.toggleViewAction() for dock in window.docks.values()]
    assert actions[4].isSeparator() and actions[5].text() == "Theme"
    assert layout.text() == "&Layout" and layout.menu() is window.layout_menu
    assert admin is window.admin_login and admin.menu() is None
    assert settings.text() == "&Settings" and settings.menu() is None
    settings.click()
    assert len(calls) == 1


@pytest.mark.parametrize(
    ("label", "key"),
    [("&View", Qt.Key.Key_V), ("&Layout", Qt.Key.Key_L), ("&Admin login", Qt.Key.Key_A), ("&Settings", Qt.Key.Key_S)],
)
def test_top_bar_mnemonics(qtbot, monkeypatch, tmp_path, label, key):
    from multiverse_tracker.ui.settings_dialog import SettingsDialog

    if QKeySequence.mnemonic("&Test").isEmpty():
        pytest.skip("Qt mnemonics are disabled on this platform")
    monkeypatch.setattr(SettingsDialog, "exec", lambda self: 0)
    host = Host()
    window = MainWindow(host, tmp_path / "s.json")
    qtbot.addWidget(window)
    host.message.emit(p.Connected("localhost:1234", "Alice", "Game", 1, 0, "seed"))
    window.show()
    window.activateWindow()
    address = window.bar.address
    address.setFocus()
    qtbot.waitUntil(address.hasFocus)

    button = next(button for button in window.menuWidget().findChildren(QToolButton) if button.text() == label)
    menu = button.menu()
    if menu is not None:
        menu.aboutToShow.connect(lambda: QTimer.singleShot(0, menu.hide))
    with qtbot.waitSignal(menu.aboutToShow if menu is not None else button.clicked):
        qtbot.keyClick(address, key, Qt.KeyboardModifier.AltModifier)


def test_settings_shortcut_works_from_a_focused_input(qtbot, monkeypatch, tmp_path):
    from multiverse_tracker.ui.settings_dialog import SettingsDialog

    calls = []
    monkeypatch.setattr(SettingsDialog, "exec", lambda self: calls.append(self) or 0)
    window = MainWindow(Host(), tmp_path / "s.json")
    qtbot.addWidget(window)
    window.show()
    window.activateWindow()
    address = window.bar.address
    address.setFocus()
    qtbot.waitUntil(address.hasFocus)

    qtbot.keyClick(address, Qt.Key.Key_Comma)
    assert address.text() == "," and not calls
    qtbot.keyClick(address, Qt.Key.Key_Comma, Qt.KeyboardModifier.ControlModifier)
    assert len(calls) == 1
    assert address.text() == ","


def test_admin_login_is_available_without_players_view_and_clears_password(qtbot, tmp_path):
    host = Host()
    window = MainWindow(host, tmp_path / "s.json")
    qtbot.addWidget(window)
    window.show()
    window.docks["Players"].toggleViewAction().trigger()
    assert not window.players_enabled()
    assert not window.admin_login.isEnabled()
    host.message.emit(p.Status("connecting", "Connecting"))
    assert not window.admin_login.isEnabled()
    host.message.emit(p.Connected("localhost:1234", "Alice", "Game", 1, 0, "seed"))
    assert window.admin_login.isEnabled()

    window.admin_login.click()
    (dialog,) = window.findChildren(QInputDialog)
    password = dialog.findChild(QLineEdit)
    assert password is not None and password.echoMode() == QLineEdit.EchoMode.Password
    password.setText("private")
    qtbot.keyClick(password, Qt.Key.Key_Return)
    assert host.sent[-1] == p.Input("!admin login private")
    assert not dialog.isVisible() and not dialog.textValue()
    assert "private" not in window.console.view.toPlainText()
    host.message.emit(p.AdminState(True))
    assert window.players.admin and not window.admin_login.isEnabled()
    assert window.admin_login.text() == "Admin logged in"
    host.message.emit(p.AdminState(False))
    assert window.admin_login.isEnabled() and window.admin_login.text() == "&Admin login"
    window.close()
    assert "private" not in window.settings_path.read_text()
    assert "private" not in window.state_path.read_text()


def test_admin_login_drops_draft_on_cancel_or_disconnect(qtbot, tmp_path):
    host = Host()
    window = MainWindow(host, tmp_path / "s.json")
    qtbot.addWidget(window)
    host.message.emit(p.Connected("localhost:1234", "Alice", "Game", 1, 0, "seed"))
    for dismiss in (
        lambda d: d.reject(),
        lambda d: host.message.emit(p.Status("disconnected", "Disconnected")),
    ):
        window.admin_login.click()
        (dialog,) = window.findChildren(QInputDialog)
        dialog.setTextValue("draft")
        dismiss(dialog)
        assert not dialog.isVisible() and not dialog.textValue()
        qtbot.waitUntil(lambda: not window.findChildren(QInputDialog))
    assert not host.sent and not window.admin_login.isEnabled()


def test_fields_are_sent_verbatim(qtbot):
    bar = ConnectionBar()
    qtbot.addWidget(bar)
    bar.address.setText(" Archipelago.gg:38281 ")
    bar.name.setText("Alice ")
    bar.password.setText("p@ss")
    with qtbot.waitSignal(bar.connect_requested) as signal:
        bar.address.returnPressed.emit()
    assert signal.args == [" Archipelago.gg:38281 ", "Alice ", "p@ss"]
    assert bar.password.echoMode() == bar.password.EchoMode.Password


def test_connection_button_has_no_reserved_space_for_empty_error(qtbot):
    bar = ConnectionBar()
    qtbot.addWidget(bar)
    bar.resize(600, bar.sizeHint().height())
    bar.show()
    layout = bar.layout()
    assert layout is not None

    def button_at_right_edge():
        return bar.button.geometry().right() == layout.contentsRect().right()

    assert bar.error.isHidden() and button_at_right_edge()
    bar.button.click()
    assert bar.error.isVisible() and bar.error.text() == "Enter an address and slot name."
    bar.address.setText("localhost:1234")
    bar.name.setText("Alice")
    bar.button.click()
    assert bar.error.isHidden()
    bar.set_connected(True)
    qtbot.waitUntil(button_at_right_edge)
    field_width = bar.address.width()
    bar.resize(900, bar.height())
    assert button_at_right_edge() and bar.address.width() > field_width


def test_connection_button_activates_with_space_and_enter(qtbot):
    bar = ConnectionBar()
    qtbot.addWidget(bar)
    bar.address.setText("localhost:1234")
    bar.name.setText("Alice")
    bar.show()
    bar.activateWindow()
    bar.button.setFocus()
    qtbot.waitUntil(bar.button.hasFocus)
    for key, modifiers in (
        (Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier),
        (Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier),
        (Qt.Key.Key_Enter, Qt.KeyboardModifier.KeypadModifier),
    ):
        bar.set_connected(False)
        with qtbot.waitSignal(bar.connect_requested) as signal:
            qtbot.keyClick(bar.button, key, modifiers)
        assert signal.args == ["localhost:1234", "Alice", ""]
        bar.set_connected(True)
        with qtbot.waitSignal(bar.disconnect_requested):
            qtbot.keyClick(bar.button, key, modifiers)


def test_enter_does_not_disconnect_a_connected_session(qtbot):
    bar = ConnectionBar()
    qtbot.addWidget(bar)
    bar.address.setText("localhost:1234")
    bar.name.setText("Alice")
    bar.set_connected(True)
    with qtbot.assertNotEmitted(bar.disconnect_requested):
        bar.address.returnPressed.emit()
        bar.name.returnPressed.emit()
    with qtbot.waitSignal(bar.disconnect_requested):
        bar.button.click()


def test_cli_passes_address_name_and_password_unchanged(monkeypatch):
    calls = []
    monkeypatch.setattr("multiverse_tracker.ui.app.run", lambda *args: calls.append(args) or 0)
    assert cli.main(["archipelago.gg:57814", "--name", "Riley S", "--password", "pw"]) == 0
    assert calls[-1] == ("archipelago.gg:57814", "Riley S", "pw")
    assert cli.main(["archipelago://Riley:pw@archipelago.gg:57814"]) == 0
    assert calls[-1] == ("archipelago://Riley:pw@archipelago.gg:57814", None, None)
    assert cli.main(["host:1234", "--name", "Bob"]) == 0
    assert calls[-1] == ("host:1234", "Bob", None)
    assert cli.main([" Archipelago.gg:38281 "]) == 0
    assert calls[-1] == (" Archipelago.gg:38281 ", None, None)


def test_connection_password_is_not_saved(qtbot, tmp_path):
    host = Host()
    window = MainWindow(host, tmp_path / "s.json")
    qtbot.addWidget(window)
    window.bar.connect_requested.emit("first.example:1", "Alice", "room-pass")
    assert host.sent[-1] == p.Connect("first.example:1", "Alice", "room-pass")
    host.message.emit(p.Connected("first.example:1", "Alice", "Game", 1, 0, "seed"))
    assert "room-pass" not in window.settings_path.read_text()


def test_settings_dialog_validates_folder(qtbot, monkeypatch, tmp_path):
    from multiverse_tracker.ui import settings_dialog

    valid = tmp_path / "valid"
    valid.mkdir()
    (valid / "manifest.json").write_text('{"version": [0, 6, 8]}')
    picks = iter([str(tmp_path), str(valid)])
    monkeypatch.setattr(settings_dialog, "choose_folder", lambda *_: next(picks))
    dialog = settings_dialog.SettingsDialog(None, "", "")
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.accept()
    assert dialog.isVisible()
    assert "Choose an Archipelago data folder" in dialog.archipelago_status.text()
    dialog.browse_archipelago()
    assert "doesn't look like" in dialog.archipelago_status.text()
    dialog.accept()
    assert dialog.isVisible()
    dialog.browse_archipelago()
    assert dialog.archipelago_status.text() == "Detected Archipelago 0.6.8"
    assert dialog.players.placeholderText() == str(valid / "Players")
    dialog.accept()
    assert not dialog.isVisible()
    assert dialog.archipelago_dir() == str(valid)
    assert dialog.players_dir() == ""


@pytest.mark.parametrize("with_manifest", [False, True])
def test_settings_saves_release_override_and_restarts(qtbot, monkeypatch, tmp_path, with_manifest):
    from multiverse_tracker.settings import load
    from multiverse_tracker.ui.settings_dialog import SettingsDialog

    data = tmp_path / "Library" / "Application Support" / "Archipelago"
    data.mkdir(parents=True)
    if with_manifest:
        (data / "manifest.json").write_text('{"version": [0, 6, 7]}')
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))

    def select_release(dialog):
        assert dialog.release.currentText() == "Auto-detect"
        if with_manifest:
            assert dialog.archipelago_status.text() == "Detected Archipelago 0.6.7"
        else:
            assert "Choose an Archipelago release" in dialog.archipelago_status.text()
        dialog.release.setCurrentIndex(dialog.release.findText("0.6.8"))
        assert dialog.archipelago_status.text() == "Using Archipelago 0.6.8"
        assert dialog.players.placeholderText() == str(data / "Players")
        dialog.accept()
        return dialog.result()

    monkeypatch.setattr(SettingsDialog, "exec", select_release)
    host = Host()
    window = MainWindow(host, tmp_path / "settings.json")
    qtbot.addWidget(window)
    window.settings.archipelago_dir = str(data) if with_manifest else "~/Library/Application Support/Archipelago"
    assert window.configure()
    assert host.stopped and host.starts == 1
    saved = load(window.settings_path)
    assert saved.archipelago_dir == str(data)
    assert saved.archipelago_release == "0.6.8"
    assert window.ensure_configured()
    reopened = SettingsDialog(None, saved.archipelago_dir, saved.players_dir, release=saved.archipelago_release)
    qtbot.addWidget(reopened)
    assert reopened.release.currentText() == "0.6.8"
    reopened.release.setCurrentIndex(0)
    assert reopened.archipelago_release() == ""


def test_settings_folder_pickers_start_at_current_or_effective_folder(qtbot, monkeypatch, tmp_path):
    from multiverse_tracker.ui import settings_dialog

    ap = tmp_path / "Archipelago"
    default = ap / "Players"
    default.mkdir(parents=True)
    override = tmp_path / "Alternate Players"
    override.mkdir()
    starts = []

    def pick(parent, title, directory):
        starts.append(directory)
        return ""

    monkeypatch.setattr(settings_dialog.QFileDialog, "getExistingDirectory", pick)
    dialog = settings_dialog.SettingsDialog(None, str(ap), str(override))
    qtbot.addWidget(dialog)
    dialog.browse_archipelago()
    dialog.browse_players()
    dialog.players.clear()
    dialog.browse_players()
    default.rmdir()
    dialog.browse_players()
    assert starts == [str(ap), str(override), str(default), str(ap)]
    assert dialog.players_dir() == ""


def test_settings_open_current_data_and_players_folders(qtbot, monkeypatch, tmp_path):
    from multiverse_tracker.ui import settings_dialog

    ap = tmp_path / "Archipelago Data"
    default = ap / "Players"
    default.mkdir(parents=True)
    override = tmp_path / "Alternate Players"
    override.mkdir()
    other_ap = tmp_path / "Other Archipelago Data"
    other_ap.mkdir()
    opened = []
    monkeypatch.setattr(settings_dialog.QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile()) or True)
    dialog = settings_dialog.SettingsDialog(None, "", "")
    qtbot.addWidget(dialog)
    assert not dialog.open_data_button.isEnabled()
    assert not dialog.open_players_button.isEnabled()

    dialog.archipelago.setText(str(ap))
    dialog.open_data_button.click()
    dialog.open_players_button.click()
    dialog.players.setText(str(override))
    dialog.archipelago.setText(str(other_ap))
    dialog.open_data_button.click()
    dialog.open_players_button.click()
    dialog.players.clear()
    assert not dialog.open_players_button.isEnabled()
    assert opened == [str(ap), str(default), str(other_ap), str(override)]
    assert not (other_ap / "Players").exists()


def test_search_settings_apply_to_existing_filters_and_suggestions_without_restarting(qtbot, monkeypatch, tmp_path):
    from test_panes import hint, snapshot

    from multiverse_tracker.settings import load
    from multiverse_tracker.ui.settings_dialog import SettingsDialog

    host = Host()
    window = MainWindow(host, tmp_path / "s.json")
    qtbot.addWidget(window)
    window.hints.apply(p.Hints([hint("Adam", "Cave Map"), hint("Adam", "Cve Map")]))
    window.hints.filter.setText("from:adam item:cave")
    checks = snapshot(1)
    checks.entries[0]["name"] = "Cve Map"
    window.checks.apply(checks)
    window.checks.filter.setText("location:cave")
    line = window.console.line
    line.setText("!hint cave")
    line.set_names(p.Names(["Cave Map", "Cve Map"], [], [], ["!hint"]))
    assert len(window.hints.model.rows) == len(line.popup_items()) == 2 and len(window.checks.model.rows) == 1

    def disable_fuzzy(dialog):
        assert dialog.fuzzy_search.isChecked() and dialog.fuzzy_min_score.isEnabled()
        dialog.fuzzy_min_score.setValue(75)
        dialog.fuzzy_require_all_terms.setChecked(True)
        dialog.fuzzy_search.setChecked(False)
        assert not dialog.fuzzy_min_score.isEnabled() and not dialog.fuzzy_require_all_terms.isEnabled()
        return 1

    monkeypatch.setattr(SettingsDialog, "exec", disable_fuzzy)
    assert window.configure()
    assert not host.stopped and host.starts == 0
    assert [row["item_name"] for row in window.hints.model.rows] == line.popup_items() == ["Cave Map"]
    assert not window.checks.model.rows
    saved = load(window.settings_path)
    assert not saved.fuzzy_search and saved.fuzzy_min_score == 75 and saved.fuzzy_require_all_terms
    again = MainWindow(Host(), window.settings_path)
    qtbot.addWidget(again)
    again.checks.apply(checks)
    again.checks.filter.setText("cave")
    assert not again.checks.model.rows


def test_first_run_opens_settings(qtbot, monkeypatch, tmp_path):
    from multiverse_tracker.ui.settings_dialog import SettingsDialog

    calls = []
    monkeypatch.setattr(SettingsDialog, "exec", lambda self: calls.append(self) or 0)
    host = Host()
    window = MainWindow(host, tmp_path / "s.json")
    qtbot.addWidget(window)
    assert not window.ensure_configured()
    assert len(calls) == 1 and host.starts == 0
    downloads = calls[0].ap_download_help
    assert 'href="https://github.com/ArchipelagoMW/Archipelago/releases"' in downloads.text()
    assert downloads.openExternalLinks()


def test_bad_archipelago_folder_reopens_settings(qtbot, monkeypatch, tmp_path):
    from multiverse_tracker.ui.settings_dialog import SettingsDialog

    calls = []
    monkeypatch.setattr(SettingsDialog, "exec", lambda self: calls.append(self) or 0)
    host = Host()
    window = MainWindow(host, tmp_path / "s.json")
    qtbot.addWidget(window)
    host.message.emit(p.Problem("archipelago_folder", "/gone doesn't look like an Archipelago install."))
    qtbot.waitUntil(lambda: len(calls) == 1)


def test_unapproved_version_prompt(qtbot, monkeypatch, tmp_path):
    from multiverse_tracker.settings import load

    host = Host()
    window = MainWindow(host, tmp_path / "s.json")
    qtbot.addWidget(window)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    host.message.emit(p.UnapprovedVersion("9.9.9", "ab" * 32))
    assert load(window.settings_path).approved_versions == {"9.9.9": "ab" * 32}
    assert host.stopped and host.starts == 1
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    host.message.emit(p.UnapprovedVersion("9.9.8", "cd" * 32))
    assert "9.9.8" not in load(window.settings_path).approved_versions
    assert "9.9.8" in window.statusBar().currentMessage()
