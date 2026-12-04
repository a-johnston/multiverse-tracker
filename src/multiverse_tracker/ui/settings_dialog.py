from os.path import expanduser
from pathlib import Path

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QWidget,
)

from multiverse_tracker.ap.install import InstallError, read_version


def choose_folder(parent: QWidget, title: str, start: str = "") -> str:
    """Show the platform's folder picker; returns "" when cancelled."""
    path = Path(expanduser(start)).absolute() if start else Path.home()
    directory = next((p for p in (path, *path.parents) if p.is_dir()), Path.home())
    return QFileDialog.getExistingDirectory(parent, title, str(directory))


class SettingsDialog(QDialog):
    def __init__(self, parent: QWidget | None, archipelago_dir: str, players_dir: str) -> None:
        super().__init__(parent)
        self.setWindowTitle("Settings")
        layout = QFormLayout(self)
        self.archipelago = QLineEdit(archipelago_dir)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self.browse_archipelago)
        row = QHBoxLayout()
        row.addWidget(self.archipelago)
        row.addWidget(browse)
        layout.addRow("Archipelago data folder", row)
        self.error = QLabel()
        self.error.setWordWrap(True)
        layout.addRow(self.error)
        self.players = QLineEdit(players_dir)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self.browse_players)
        row = QHBoxLayout()
        row.addWidget(self.players)
        row.addWidget(browse)
        layout.addRow("Players folder (optional)", row)
        self.archipelago.textChanged.connect(self._placeholder)
        self._placeholder()
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        layout.addRow(box)
        self.resize(560, self.sizeHint().height())

    def _placeholder(self) -> None:
        self.players.setPlaceholderText(str(Path(self.archipelago.text()) / "Players"))

    def archipelago_dir(self) -> str:
        return self.archipelago.text()

    def players_dir(self) -> str:
        return self.players.text()

    def accept(self) -> None:
        try:
            read_version(Path(self.archipelago_dir()))
        except InstallError as e:
            self.error.setText(str(e))
            return
        super().accept()

    def browse_archipelago(self) -> None:
        path = choose_folder(self, "Archipelago data folder", self.archipelago.text())
        if path:
            self.archipelago.setText(path)

    def browse_players(self) -> None:
        start = self.players.text()
        if not start and self.archipelago.text():
            start = self.players.placeholderText()  # The effective default, even with no override.
        path = choose_folder(self, "Players folder", start)
        if path:
            self.players.setText(path)
