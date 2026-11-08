from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


def choose_folder(parent: QWidget, title: str, start: str = "") -> str:
    """Show the platform's folder picker; returns "" when cancelled."""
    return QFileDialog.getExistingDirectory(parent, title, start)


class SettingsDialog(QDialog):
    """World folders and the players YAML folder, each picked with the native folder dialog."""

    def __init__(self, parent: QWidget | None, worlds_dirs: list[str], players_dir: str) -> None:
        super().__init__(parent)
        self.setWindowTitle("Settings")
        layout = QFormLayout(self)

        self.worlds = QListWidget()
        self.worlds.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.worlds.addItems(worlds_dirs)
        self.worlds.setToolTip("Folders holding .apworld files or unpacked world folders")
        add, remove = QPushButton("Add…"), QPushButton("Remove")
        add.clicked.connect(self.add_world_folder)
        remove.clicked.connect(self.remove_world_folders)
        self.worlds.itemSelectionChanged.connect(lambda: remove.setEnabled(bool(self.worlds.selectedItems())))
        remove.setEnabled(False)
        buttons_column = QVBoxLayout()
        buttons_column.addWidget(add)
        buttons_column.addWidget(remove)
        buttons_column.addStretch()
        worlds_row = QHBoxLayout()
        worlds_row.addWidget(self.worlds)
        worlds_row.addLayout(buttons_column)
        layout.addRow("World folders", worlds_row)

        self.players = QLineEdit(players_dir)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self.browse_players)
        players_row = QHBoxLayout()
        players_row.addWidget(self.players)
        players_row.addWidget(browse)
        layout.addRow("Players YAML folder", players_row)

        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        layout.addRow(box)
        self.resize(560, self.sizeHint().height())

    def worlds_dirs(self) -> list[str]:
        return [self.worlds.item(i).text() for i in range(self.worlds.count())]

    def players_dir(self) -> str:
        return self.players.text().strip()

    def add_world_folder(self) -> None:
        current = self.worlds.currentItem()
        path = choose_folder(self, "Add world folder", current.text() if current else "")
        if path and path not in self.worlds_dirs():
            self.worlds.addItem(path)

    def remove_world_folders(self) -> None:
        for item in self.worlds.selectedItems():
            self.worlds.takeItem(self.worlds.row(item))

    def browse_players(self) -> None:
        path = choose_folder(self, "Players YAML folder", self.players.text())
        if path:
            self.players.setText(path)
