from PySide6.QtCore import QObject, Signal, Qt
from PySide6.QtWidgets import QApplication
from multiverse_tracker.ui.main_window import MainWindow
from multiverse_tracker.ui.connection_bar import ConnectionBar
from multiverse_tracker.session import protocol as p


class Host(QObject):
    message = Signal(object)
    crashed = Signal(str)
    def __init__(self):
        super().__init__(); self.sent = []; self.stopped = False
    def send(self, msg): self.sent.append(msg)
    def stop(self): self.stopped = True


def test_tabs_layout_settings_and_close(qtbot, tmp_path):
    host = Host(); window = MainWindow(host, tmp_path / 's.json'); qtbot.addWidget(window)
    assert set(window.tabifiedDockWidgets(window.docks['Checks'])) == {window.docks['Hints'], window.docks['Console']}
    window.splitDockWidget(window.docks['Checks'], window.docks['Console'], Qt.Orientation.Vertical)
    host.message.emit(p.Connected('localhost:1234', 'Alice', 'Game', 1, 0, 'seed'))
    window.close(); assert host.stopped
    again = MainWindow(Host(), tmp_path / 's.json'); qtbot.addWidget(again)
    assert again.docks['Console'] not in again.tabifiedDockWidgets(again.docks['Checks'])
    assert again.bar.name.text() == 'Alice' and again.bar.address.text() == 'localhost:1234'


def test_paste_and_connect(qtbot):
    bar = ConnectionBar(); qtbot.addWidget(bar)
    bar.address.setText('archipelago.gg:1234'); bar.address.setSelection(15, 4)
    QApplication.clipboard().setText('archipelago.gg:57814'); bar.address.paste()
    assert bar.address.text() == 'archipelago.gg:57814'
    bar.name.setText('Alice')
    with qtbot.waitSignal(bar.connect_requested) as signal:
        bar.address.returnPressed.emit()
    assert signal.args == ['archipelago.gg:57814', 'Alice']
    bar.address.setText('abc'); bar.connect_clicked()
    assert bar.error.text()


def test_single_character_not_normalized(qtbot):
    bar = ConnectionBar(); qtbot.addWidget(bar)
    qtbot.keyClicks(bar.address, '5')
    assert bar.address.text() == '5'
