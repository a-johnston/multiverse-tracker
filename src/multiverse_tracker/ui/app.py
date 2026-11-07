import sys
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from multiverse_tracker.paths import data_dir
from multiverse_tracker.ui.session_host import SessionHost
from multiverse_tracker.ui.main_window import MainWindow


def run(address=None, name=None, password=None):
    app = QApplication.instance() or QApplication(sys.argv)
    host = SessionHost(); window = MainWindow(host, data_dir() / 'settings.json')
    if address: window.bar.address.setText(address)
    if name: window.bar.name.setText(name)
    window.password = password or ''
    window.show(); host.start()
    if address: QTimer.singleShot(0, window.bar.connect_clicked)
    app.aboutToQuit.connect(host.stop)
    app.aboutToQuit.connect(window.bot_host.stop)
    return app.exec()
