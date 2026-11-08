import sys
from typing import cast

from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from multiverse_tracker.paths import data_dir
from multiverse_tracker.ui.main_window import MainWindow
from multiverse_tracker.ui.session_host import SessionHost


def apply_theme(app: QApplication) -> None:
    """One dark look everywhere, because the tracker's group colors are only readable on dark."""
    app.setStyle("Fusion")
    palette = QPalette()
    role = QPalette.ColorRole
    for roles, value in [
        ((role.Window, role.Button, role.ToolTipBase), "#2b2b2b"),
        ((role.Base,), "#1e1e1e"),
        ((role.AlternateBase,), "#262626"),
        ((role.WindowText, role.Text, role.ButtonText, role.ToolTipText), "#dddddd"),
        ((role.PlaceholderText,), "#888888"),
        ((role.BrightText,), "#ffffff"),
        ((role.Highlight,), "#3d6ea5"),
        ((role.HighlightedText,), "#ffffff"),
        ((role.Link,), "#6495ED"),
    ]:
        for item in roles:
            palette.setColor(item, QColor(value))
    for item in (role.WindowText, role.Text, role.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, item, QColor("#777777"))
    app.setPalette(palette)


def run(address: str | None = None, name: str | None = None, password: str | None = None) -> int:
    app = cast(QApplication, QApplication.instance() or QApplication(sys.argv))
    apply_theme(app)
    host = SessionHost()
    window = MainWindow(host, data_dir() / "settings.json")
    if address:
        window.bar.address.setText(address)
    if name:
        window.bar.name.setText(name)
    window.bar.password.setText(password or "")
    if not window.ensure_configured():
        window.close()
        return 0
    window.show()
    host.start()
    if address:
        QTimer.singleShot(0, window.bar.connect_clicked)
    app.aboutToQuit.connect(host.stop)
    app.aboutToQuit.connect(window.bot_host.stop)
    return app.exec()
