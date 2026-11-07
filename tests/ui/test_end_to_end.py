"""The real window, session process and bot process against a real server.

Other UI tests use a fake host, so they can't see how the processes' output combines.
"""

import json
from pathlib import Path

import pytest

from multiverse_tracker.ap.bootstrap import AP_DIRNAME, sync_worlds
from multiverse_tracker.paths import HOME_ENV
from multiverse_tracker.ui.main_window import MainWindow
from multiverse_tracker.ui.session_host import SessionHost

FIXTURES = Path(__file__).parents[1] / "fixtures"


@pytest.mark.integration
def test_tracker_and_bot_share_one_clean_console(
    qtbot, ap_home, local_server, tmp_path, monkeypatch
):
    home = tmp_path / "home"
    home.mkdir()
    (home / AP_DIRNAME).symlink_to(ap_home / AP_DIRNAME, target_is_directory=True)
    sync_worlds([FIXTURES / "worlds"], home)
    players = str(FIXTURES / "players")
    (home / "settings.json").write_text(
        json.dumps({"players_dir": players, "worlds_dirs": []})
    )
    monkeypatch.setenv(HOME_ENV, str(home))

    host = SessionHost()
    window = MainWindow(host, home / "settings.json")
    qtbot.addWidget(window)
    window.show()
    host.start()
    try:
        window.bar.address.setText(local_server.address)
        window.bar.name.setText("Alice")
        window.bar.connect_clicked()
        qtbot.waitUntil(
            lambda: (
                {"Free 1", "Free 2"}
                <= {row["name"] for row in window.checks.model.rows}
            ),
            timeout=40000,
        )
        assert "Checks 0/11" in window.strip.text()

        window.bot.address.setText(local_server.address)
        window.bot.admin_slot.setText("Alice")
        window.bot.password.setText("testpass")
        window.bot.players_dir.setText(players)
        window.bot.toggle()
        qtbot.waitUntil(
            lambda: window.bot.status.text() == "Bot running", timeout=40000
        )

        window.console_input("!admin /players")
        text = window.console.view.toPlainText
        qtbot.waitUntil(
            lambda: "players of 2 connected" in text().rsplit("!admin /players", 1)[-1],
            timeout=15000,
        )
        lines = text().splitlines()
        assert (
            lines.count("Alice: !admin /players") == 1
        )  # from the host's session, not repeated by the bot
        assert sum("2 players of 2 connected" in line for line in lines) == 1
        assert (
            "testpass" not in text() and "testpass" not in window.bot.log.toPlainText()
        )

        window.bot.toggle()
        qtbot.waitUntil(lambda: not window.bot.running, timeout=15000)
    finally:
        window.close()
