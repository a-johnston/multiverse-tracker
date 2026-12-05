import json

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QInputDialog, QMessageBox
from test_shell import Host

from multiverse_tracker.session import protocol as p
from multiverse_tracker.ui.main_window import MainWindow


def menu_texts(window):
    window._fill_layout_menu()
    return [action.text() for action in window.layout_menu.actions() if not action.isSeparator()]


def save_as(window, monkeypatch, name, *, replace=True):
    monkeypatch.setattr(QInputDialog, "getText", lambda *_: (name, True))
    answer = QMessageBox.StandardButton.Yes if replace else QMessageBox.StandardButton.No
    monkeypatch.setattr(QMessageBox, "question", lambda *_: answer)
    window.save_layout_as()


def split(window):
    return window.docks["Console"] not in window.tabifiedDockWidgets(window.docks["Checks"])


def test_save_and_load_a_layout(qtbot, tmp_path, monkeypatch):
    window = MainWindow(Host(), tmp_path / "s.json")
    qtbot.addWidget(window)
    assert menu_texts(window) == ["Save layout as…", "Delete layout", "Reset to default layout"]
    window.splitDockWidget(window.docks["Checks"], window.docks["Console"], Qt.Orientation.Vertical)
    window.hints.view.horizontalHeader().moveSection(5, 1)
    save_as(window, monkeypatch, "  Streaming  ")
    assert menu_texts(window) == ["Streaming", "Save layout as…", "Delete layout", "Reset to default layout"]

    window.reset_layout()
    assert not split(window) and window.hints.view.horizontalHeader().logicalIndex(1) != 5
    window.layout_menu.actions()[0].trigger()
    assert split(window) and window.hints.view.horizontalHeader().logicalIndex(1) == 5

    again = MainWindow(Host(), window.settings_path)  # Saved layouts outlive the window.
    qtbot.addWidget(again)
    again.reset_layout()
    again.load_layout("Streaming")
    assert split(again)


def test_replacing_and_deleting_ask_first(qtbot, tmp_path, monkeypatch):
    window = MainWindow(Host(), tmp_path / "s.json")
    qtbot.addWidget(window)
    save_as(window, monkeypatch, "Compact")
    window.splitDockWidget(window.docks["Checks"], window.docks["Console"], Qt.Orientation.Vertical)
    save_as(window, monkeypatch, "Compact", replace=False)
    window.load_layout("Compact")
    assert not split(window)  # Declining kept the old one.

    window._fill_layout_menu()
    delete = window.delete_layout_menu
    assert delete.isEnabled() and [a.text() for a in delete.actions()] == ["Compact"]
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.No)
    delete.actions()[0].trigger()
    assert "Compact" in window.layouts
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
    window.delete_layout("Compact")
    assert window.layouts == {} and json.loads(window.layouts_path.read_text()) == {"layouts": {}}
    window._fill_layout_menu()
    assert not window.delete_layout_menu.isEnabled()


def test_a_layout_without_players_switches_them_off(qtbot, tmp_path, monkeypatch):
    host = Host()
    window = MainWindow(host, tmp_path / "s.json")
    qtbot.addWidget(window)
    window.show()
    window.docks["Players"].close()
    save_as(window, monkeypatch, "No players")
    window.reset_layout()
    assert host.sent[-1] == p.SetPlayersEnabled(True)
    window.load_layout("No players")
    assert host.sent[-1] == p.SetPlayersEnabled(False) and not window.players_enabled()


def test_unreadable_layouts_are_ignored(qtbot, tmp_path):
    (tmp_path / "layouts.json").write_text(json.dumps({"layouts": {"Bad": {"state": "!!", "geometry": 5}, "Worse": []}}))
    window = MainWindow(Host(), tmp_path / "s.json")
    qtbot.addWidget(window)
    assert list(window.layouts) == ["Bad"]
    window.load_layout("Bad")
    assert window.statusBar().currentMessage() == "The panes of layout “Bad” couldn't be restored."
    assert set(window.tabifiedDockWidgets(window.docks["Checks"])) == {window.docks[n] for n in ("Hints", "Console", "Players")}
