import pytest
from test_shell import Host

from multiverse_tracker.session import protocol as p
from multiverse_tracker.ui.bot_pane import BotPane
from multiverse_tracker.ui.main_window import MainWindow
from multiverse_tracker.ui.routing import route_console_input
from multiverse_tracker.ui.session_host import BotHost


@pytest.mark.parametrize(
    "text,running,target",
    [
        ("!admin /players", True, "bot"),
        ("!admin login secret", True, "drop"),
        ("!admin /players", False, "session"),
        ("!admin login secret", False, "session"),
        ("!hint Lamp", True, "session"),
        ("hello", True, "session"),
        (' !ADMIN   "login" secret', True, "drop"),
    ],
)
def test_routing(text, running, target):
    result = route_console_input(text, running)
    assert result.target == target
    if target == "drop":
        assert result.notice is not None and "secret" not in repr(result)


def test_hidden_persisted_bot_and_console_routing(qtbot, tmp_path):
    host, bot_host = Host(), Host()
    window = MainWindow(host, tmp_path / "s.json", bot_host=bot_host)
    qtbot.addWidget(window)
    assert window.docks["Bot"].isHidden()
    window.docks["Bot"].show()
    window.bot.apply(p.BotStatus(True, "running"))
    window.console.submitted.emit("!admin /players")
    assert bot_host.sent[-1] == p.BotAdmin("/players") and not host.sent
    window.console.submitted.emit("!admin login secret")
    assert "secret" not in window.console.view.toPlainText()
    bot_host.message.emit(p.BotAdminOutput("Players: Alice"))
    assert "Players: Alice" in window.console.view.toPlainText()
    window.close()
    assert bot_host.stopped
    again = MainWindow(Host(), tmp_path / "s.json", bot_host=Host())
    qtbot.addWidget(again)
    assert not again.docks["Bot"].isHidden()


def row(name="Alice", **changes):
    return {
        "name": name,
        "count": 0,
        "state": "Ready",
        "hints_used": 1,
        "reserved": 1,
        "reconstruction": "YAML approximation (unvalidated)",
        "connected": True,
        "opted_out": False,
        "goal": False,
        "go_mode": False,
        **changes,
    }


def test_pass_controls_scope_bound_and_no_spoiler_preview(qtbot):
    host = Host()
    pane = BotPane(host)
    qtbot.addWidget(pane)
    pane.apply(p.BotSlots([row(), row("Bob"), row("Jo", opted_out=True)]))
    pane.apply(p.BotStatus(True, "Bot running"))
    pane.only_stuck.setChecked(False)
    pane.per_player.setValue(2)
    pane.allow_unvalidated.setChecked(True)
    assert "up to 4 hints" in pane.run_button.text()
    pane.scope.setCurrentIndex(1)
    assert not pane.run_button.isEnabled()
    pane.run_pass()
    assert not host.sent  # no selection must never target everyone
    pane.view.selectRow(0)
    pane.run_pass()
    assert host.sent[-1] == p.BotRunPass(["Alice"], False, 2, 10, True, False)
    assert not pane.run_button.isEnabled() and pane.cancel_button.isEnabled()
    pane.cancel_button.click()
    assert host.sent[-1] == p.BotCancelPass()
    pane.apply(p.BotPassStatus(False, 1, 2, 1, 0, 0, "Pass cancelled"))
    assert pane.run_button.isEnabled() and "1 confirmed" in pane.progress.text()
    pane.opt_out()
    assert host.sent[-1] == p.BotSetOptedOut("Alice", True)
    assert not any("item" in key for key, _ in pane.model.columns)


def test_passwords_sent_only_on_pipe(qtbot):
    host = BotHost()
    assert host.process.arguments() == ["-m", "multiverse_tracker.bot", "--ipc"]
    fake = Host()
    pane = BotPane(fake)
    qtbot.addWidget(pane)
    pane.address.setText("1234")
    pane.players_dir.setText("/players")
    pane.password.setText("not-in-argv")
    pane.room_password.setText("room-secret")
    pane.toggle()
    assert fake.sent[-1] == p.BotStart("archipelago.gg:1234", "not-in-argv", "/players", None, "room-secret")
    assert not pane.password.text() and not pane.room_password.text()
    assert "not-in-argv" not in repr(fake.sent[-1]) and "room-secret" not in repr(fake.sent[-1])


def test_slot_table_human_readable_and_selection_preserved(qtbot):
    pane = BotPane(Host())
    qtbot.addWidget(pane)
    pane.apply(p.BotSlots([row(), row("Bob", count=None, connected=False)]))
    pane.view.selectRow(0)
    pane.apply(p.BotSlots([row("Bob", count=None, connected=False), row()]))
    assert [r["name"] for r in pane.selected()] == ["Alice"]
    cell = {key: pane.model.data(pane.model.index(0, i)) for i, (key, _) in enumerate(pane.model.columns)}
    assert cell["count"] == "Unknown" and cell["connected"] == "No"
    assert cell["opted_out"] == "No"


def test_starting_bot_remembers_players_folder(qtbot, tmp_path):
    window = MainWindow(Host(), tmp_path / "s.json", bot_host=Host())
    qtbot.addWidget(window)
    window.bot.address.setText("1234")
    window.bot.password.setText("pw")
    window.bot.players_dir.setText("/players")
    window.bot.toggle()
    window.close()
    again = MainWindow(Host(), tmp_path / "s.json", bot_host=Host())
    qtbot.addWidget(again)
    assert again.bot.players_dir.text() == "/players"
