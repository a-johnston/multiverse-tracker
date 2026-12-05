import sys
from typing import cast

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from multiverse_tracker.paths import data_dir
from multiverse_tracker.ui.main_window import MainWindow
from multiverse_tracker.ui.session_host import SessionHost


def run(address: str | None = None, name: str | None = None, password: str | None = None) -> int:
    app = cast(QApplication, QApplication.instance() or QApplication(sys.argv))
    app.setStyle("Fusion")  # Fusion draws from the palette on every platform, so themes look the same everywhere.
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
    return app.exec()
