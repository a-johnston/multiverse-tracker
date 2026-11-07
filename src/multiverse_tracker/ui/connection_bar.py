from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPushButton, QWidget

from multiverse_tracker.address import InvalidAddress, normalize


class ConnectionBar(QWidget):
    connect_requested = Signal(str, str)
    disconnect_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.address = QLineEdit()
        self.address.setPlaceholderText("archipelago.gg:port")
        self.name = QLineEdit()
        self.name.setPlaceholderText("Slot name")
        self.button = QPushButton("Connect")
        self.error = QLabel()
        self.connected = False
        self._previous = ""
        layout = QHBoxLayout(self)
        for widget in (self.address, self.name, self.button, self.error):
            layout.addWidget(widget)
        self.address.textChanged.connect(self._remember)
        self.address.textEdited.connect(self._edited)
        self.address.returnPressed.connect(self._enter)
        self.name.returnPressed.connect(self._enter)
        self.button.clicked.connect(self.connect_clicked)
        self._before_edit = ""

    def _remember(self, value: str) -> None:
        self._previous, self._before_edit = (
            self._before_edit if hasattr(self, "_before_edit") else "",
            value,
        )

    def _edited(self, value: str) -> None:
        # textChanged precedes textEdited, and _previous is the pre-edit text.
        before, after = self._previous, value
        while before and after and before[0] == after[0]:
            before, after = before[1:], after[1:]
        while before and after and before[-1] == after[-1]:
            before, after = before[:-1], after[:-1]
        if len(after) >= 2:
            try:
                self.address.setText(normalize(value))
            except InvalidAddress:
                pass

    def _enter(self) -> None:
        # Enter connects. Only the button may disconnect.
        if not self.connected:
            self.connect_clicked()

    def connect_clicked(self) -> None:
        if self.connected:
            self.disconnect_requested.emit()
            return
        try:
            address = normalize(self.address.text())
            if not self.name.text().strip():
                raise InvalidAddress("Enter a slot name.")
        except InvalidAddress as error:
            self.error.setText(str(error))
            return
        self.error.clear()
        self.address.setText(address)
        self.connect_requested.emit(address, self.name.text())

    def set_connected(self, value: bool) -> None:
        self.connected = value
        self.button.setText("Disconnect" if value else "Connect")
