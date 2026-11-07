import time

import pytest
from test_shell import Host

from multiverse_tracker.session import protocol as p
from multiverse_tracker.ui.bot_pane import BotPane
from multiverse_tracker.ui.main_window import MainWindow
from multiverse_tracker.ui.routing import route_console_input
from multiverse_tracker.ui.session_host import BotHost
from multiverse_tracker.ui.status_strip import StatusStrip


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
        assert "secret" not in repr(result) and "secret" not in result.notice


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


def test_bot_actions_and_no_preview(qtbot):
    host = Host()
    pane = BotPane(host)
    qtbot.addWidget(pane)
    row = {
        "name": "Alice",
        "count": 0,
        "state": "stuck",
        "stuck_seconds": 600,
        "hints_used": 1,
        "cap": 10,
        "next_eligible_at": None,
        "presence": "not seen",
        "connected": True,
        "paused": False,
        "opted_out": False,
    }
    pane.apply(p.BotSlots([row]))
    pane.view.selectRow(0)
    pane.grant_now()
    assert host.sent[-1] == p.BotGrantNow("Alice")
    pane.pause()
    assert host.sent[-1] == p.BotSetPaused("Alice", True)
    pane.opt_out()
    assert host.sent[-1] == p.BotSetOptedOut("Alice", True)
    assert not any("item" in key for key, _ in pane.model.columns)
    assert "not seen" in str(pane.model.rows)


def test_password_sent_only_on_pipe(qtbot):
    host = BotHost()
    assert host.process.arguments() == ["-m", "multiverse_tracker.bot", "--ipc"]
    fake = Host()
    pane = BotPane(fake)
    qtbot.addWidget(pane)
    pane.address.setText("1234")
    pane.players_dir.setText("/players")
    pane.password.setText("not-in-argv")
    pane.toggle()
    assert (
        isinstance(fake.sent[-1], p.BotStart)
        and fake.sent[-1].password == "not-in-argv"
    )
    assert not pane.password.text()


def test_slot_table_is_human_readable(qtbot):
    pane = BotPane(Host())
    qtbot.addWidget(pane)
    pane.apply(
        p.BotSlots(
            [
                {
                    "name": "Alice",
                    "count": 0,
                    "state": "stuck",
                    "stuck_seconds": 125.4,
                    "hints_used": 1,
                    "cap": 10,
                    "next_eligible_at": 1794023250.3,
                    "presence": "not seen",
                    "connected": True,
                    "paused": True,
                    "opted_out": False,
                }
            ]
        )
    )
    cell = {
        key: pane.model.data(pane.model.index(0, i))
        for i, (key, _) in enumerate(pane.model.columns)
    }
    assert cell["stuck_seconds"] == "2m 05s"
    assert cell["next_eligible_at"] == time.strftime(
        "%H:%M:%S", time.localtime(1794023250.3)
    )
    assert cell["paused"] == "Yes" and cell["opted_out"] == ""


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


def test_bk_next_eligible_time_is_shown(qtbot):
    strip = StatusStrip()
    qtbot.addWidget(strip)
    strip.apply(
        p.SnapshotMsg(
            [],
            {},
            "no",
            {
                "state": "cooldown",
                "hints_used": 1,
                "cap": 10,
                "next_eligible_at": 1794023250,
            },
        )
    )
    assert time.strftime("%H:%M", time.localtime(1794023250)) in strip.text()


def test_slot_table_shows_whether_the_bot_is_attached(qtbot):
    pane = BotPane(Host())
    qtbot.addWidget(pane)
    row = {
        "name": "Alice",
        "count": 0,
        "state": "armed",
        "stuck_seconds": 0,
        "hints_used": 0,
        "cap": 10,
        "next_eligible_at": None,
        "presence": "not seen",
        "connected": True,
        "paused": False,
        "opted_out": False,
    }
    pane.apply(p.BotSlots([row, {**row, "name": "Bob", "connected": False}]))
    column = [key for key, _ in pane.model.columns].index("connected")
    assert [pane.model.data(pane.model.index(i, column)) for i in range(2)] == [
        "Yes",
        "No",
    ]
