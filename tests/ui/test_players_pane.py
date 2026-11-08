import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QMenu, QPushButton
from test_shell import Host

from multiverse_tracker.session import protocol as p
from multiverse_tracker.ui.main_window import MainWindow
from multiverse_tracker.ui.players_pane import PlayersPane


def row(name="Bob", state="BK", age=0, **extra):
    return {
        "slot": 2,
        "name": name,
        "game": "Game",
        "state": state,
        "in_logic": 0,
        "glitched": 1,
        "checked": 3,
        "total": 11,
        "last_check": time.time() - age * 60,
        "yaml": "/bob.yaml",
        "options": "mode: normal",
        "assigned": name,
        **extra,
    }


def test_sort_and_dim(qtbot):
    pane = PlayersPane()
    qtbot.addWidget(pane)
    pane.apply(p.Players([row("Going", "Going", 1), row("BK10", age=10), row("Goal", "Goal"), row("BK40", age=40)], "", []))
    assert [r["name"] for r in pane.model.rows] == ["BK40", "BK10", "Going", "Goal"]
    assert pane.model.data(pane.model.index(3, 0), Qt.ItemDataRole.ForegroundRole) == QColor("#999999")
    assert pane.model.data(pane.model.index(0, 0), Qt.ItemDataRole.ToolTipRole) == "BK40 · YAML: /bob.yaml\nmode: normal"
    assert pane.model.data(pane.model.index(1, 6)) == "10 min ago"
    assert pane.model.data(pane.model.index(0, 5)) == "3 / 11"


def test_hint_buttons_follow_admin(qtbot):
    pane = PlayersPane()
    qtbot.addWidget(pane)
    pane.show()
    pane.apply(p.Players([row()], "", ["Bob"]))

    def button():
        widget = pane.view.indexWidget(pane.model.index(0, 7))
        assert isinstance(widget, QPushButton)
        return widget

    assert button().isHidden()
    pane.apply(p.AdminState(True))
    assert button().isVisible()
    with qtbot.waitSignal(pane.hint_requested) as signal:
        button().click()
    assert signal.args == ["Bob"]
    pane.apply(p.AdminState(False))
    assert button().isHidden()


def test_login_sends_and_clears(qtbot, tmp_path):
    host = Host()
    window = MainWindow(host, tmp_path / "s.json")
    qtbot.addWidget(window)
    window.players.password.setText("private")
    window.players.login.click()
    assert host.sent[-1] == p.Input("!admin login private")
    assert window.players.password.text() == ""
    window.close()
    assert "private" not in window.settings_path.read_text() if window.settings_path.exists() else True


def test_assign_menu_emits(qtbot):
    pane = PlayersPane()
    qtbot.addWidget(pane)
    pane.apply(p.Players([row()], "", ["Alice", "Bob"]))
    menu = pane.assignment_menu(pane.model.rows[0])
    submenu = menu.actions()[0].menu()
    assert isinstance(submenu, QMenu)
    assert [a.text() for a in submenu.actions()] == ["Alice", "Bob"]
    with qtbot.waitSignal(pane.assign_requested) as signal:
        submenu.actions()[0].trigger()
    assert signal.args == ["Bob", "Alice"]


def test_status_line(qtbot):
    pane = PlayersPane()
    qtbot.addWidget(pane)
    pane.apply(p.Players([], "Tracker unavailable; retrying.", []))
    assert pane.status.text() == "Tracker unavailable; retrying."


def test_error_row_shows_reason_and_no_hint_button(qtbot):
    pane = PlayersPane()
    qtbot.addWidget(pane)
    pane.apply(p.AdminState(True))
    failed = row("Carol", "Error", in_logic=None, glitched=None, yaml="", options="Couldn't load this world: not installed")
    pane.apply(p.Players([failed, row("Bob", "Going", 1)], "", []))
    assert [r["name"] for r in pane.model.rows] == ["Bob", "Carol"]  # Errors sort last.
    model = pane.model
    assert model.index(1, 3).data() == "–" and model.index(1, 4).data() == "–"
    assert model.index(1, 0).data(Qt.ItemDataRole.ToolTipRole) == "Carol\nCouldn't load this world: not installed"
    assert model.index(1, 0).data(Qt.ItemDataRole.ForegroundRole) == QColor("#EE0000")
    buttons = [pane.view.indexWidget(model.index(i, 7)) for i in range(2)]
    assert not buttons[0].isHidden() and buttons[1].isHidden()


def test_closing_players_tab_turns_the_feature_off(qtbot, tmp_path):
    host = Host()
    window = MainWindow(host, tmp_path / "s.json")
    qtbot.addWidget(window)
    window.show()
    window.docks["Checks"].raise_()  # Tabbing away from Players doesn't count as closing it.
    assert window.players_enabled()
    assert not any(isinstance(m, p.SetPlayersEnabled) for m in host.sent), host.sent
    window.docks["Players"].toggleViewAction().trigger()
    assert host.sent[-1] == p.SetPlayersEnabled(False) and not window.players_enabled()
    window.bar.address.setText("localhost:1")
    window.bar.name.setText("Alice")
    window.bar.connect_clicked()
    assert host.sent[-2:] == [p.SetPlayersEnabled(False), p.Connect("localhost:1", "Alice", "")]
    window.docks["Players"].toggleViewAction().trigger()
    assert host.sent[-1] == p.SetPlayersEnabled(True)
