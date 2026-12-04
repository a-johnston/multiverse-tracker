from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPushButton, QWidget

from multiverse_tracker.ui.keyboard import enable_enter_activation


class ConnectionBar(QWidget):
    connect_requested = Signal(str, str, str)
    disconnect_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.address = QLineEdit()
        self.address.setPlaceholderText("Address or room URL")
        self.name = QLineEdit()
        self.name.setPlaceholderText("Slot name")
        self.password = QLineEdit()
        self.password.setPlaceholderText("Room password")
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.button = QPushButton("Connect")
        enable_enter_activation(self.button)
        self.error = QLabel()
        self.error.hide()
        self.connected = False
        layout = QHBoxLayout(self)
        for widget in (self.address, self.name, self.password, self.button, self.error):
            layout.addWidget(widget)
        for field in (self.address, self.name, self.password):
            field.returnPressed.connect(self._enter)
        self.button.clicked.connect(self.connect_clicked)

    def _enter(self) -> None:
        if not self.connected:
            self.connect_clicked()

    def connect_clicked(self) -> None:
        if self.connected:
            self.disconnect_requested.emit()
            return
        if not self.address.text() or not self.name.text():
            self._set_error("Enter an address and slot name.")
            return
        self._set_error("")
        self.connect_requested.emit(self.address.text(), self.name.text(), self.password.text())

    def _set_error(self, text: str) -> None:
        self.error.setText(text)
        self.error.setVisible(bool(text))

    def set_connected(self, value: bool) -> None:
        self.connected = value
        self.button.setText("Disconnect" if value else "Connect")
        if value:
            self._set_error("")
