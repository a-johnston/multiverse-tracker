"""The real window and single session process against a real Archipelago server."""

import json
from pathlib import Path

import pytest
from PySide6.QtWidgets import QInputDialog

from multiverse_tracker.ap.bootstrap import AP_DIRNAME
from multiverse_tracker.paths import HOME_ENV
from multiverse_tracker.ui.main_window import MainWindow
from multiverse_tracker.ui.session_host import SessionHost

FIXTURES = Path(__file__).parents[1] / "fixtures"


@pytest.mark.integration
def test_tracker_players_share_one_clean_console(qtbot, ap_home, ap_folder, webhost_server, tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    (home / AP_DIRNAME).symlink_to(ap_home / AP_DIRNAME, target_is_directory=True)
    (home / "settings.json").write_text(json.dumps({"archipelago_dir": str(ap_folder)}))
    monkeypatch.setenv(HOME_ENV, str(home))
    host = SessionHost()
    window = MainWindow(host, home / "settings.json")
    qtbot.addWidget(window)
    window.show()
    host.start()
    try:
        window.bar.address.setText(webhost_server)
        window.bar.name.setText("Alice")
        window.bar.connect_clicked()
        qtbot.waitUntil(lambda: {"Free 1", "Free 2"} <= {r["name"] for r in window.checks.model.rows}, timeout=40000)
        qtbot.waitUntil(
            lambda: len(window.players.model.rows) == 2 and all(r["can_hint"] for r in window.players.model.rows), timeout=15000
        )
        assert "Checks 0/11" in window.strip.text()
        window.admin_login.click()
        (dialog,) = window.findChildren(QInputDialog)
        dialog.setTextValue("testpass")
        dialog.accept()
        qtbot.waitUntil(lambda: window.players.admin, timeout=15000)
        assert window.admin_login.text() == "Admin logged in"
        window.docks["Players"].raise_()
        hint_column = window.players.model.columnCount() - 1
        qtbot.waitUntil(lambda: window.players.view.indexWidget(window.players.model.index(0, hint_column)).isVisible())
        window.console_input("!admin /players")
        text = window.console.view.toPlainText
        qtbot.waitUntil(lambda: "players of 2 connected" in text().rsplit("!admin /players", 1)[-1], timeout=15000)
        lines = text().splitlines()
        assert sum("1 players of 2 connected" in line for line in lines) == 1
        assert "testpass" not in text()
        assert host.log_path is not None
        assert "testpass" not in host.log_path.read_text()
    finally:
        window.close()
