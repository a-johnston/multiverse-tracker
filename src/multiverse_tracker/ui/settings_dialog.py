from os.path import expanduser
from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QWidget,
)

from multiverse_tracker.ap.install import InstallError, read_version
from multiverse_tracker.fuzzy import DEFAULT_SEARCH, MAX_SCORE_PERCENT, MIN_SCORE_PERCENT, SearchOptions


def choose_folder(parent: QWidget, title: str, start: str = "") -> str:
    """Show the platform's folder picker; returns "" when cancelled."""
    path = Path(expanduser(start)).absolute() if start else Path.home()
    directory = next((p for p in (path, *path.parents) if p.is_dir()), Path.home())
    return QFileDialog.getExistingDirectory(parent, title, str(directory))


class SettingsDialog(QDialog):
    def __init__(
        self, parent: QWidget | None, archipelago_dir: str, players_dir: str, search: SearchOptions = DEFAULT_SEARCH
    ) -> None:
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

        search_group = QGroupBox("Search")
        search_form = QFormLayout(search_group)
        self.fuzzy_search = QCheckBox("Enable fuzzy search")
        self.fuzzy_search.setToolTip(
            "Applies to Checks, Hints, Slot data, and Console suggestions. Off requires every term to match literally."
        )
        self.fuzzy_min_score = QSpinBox()
        self.fuzzy_min_score.setRange(MIN_SCORE_PERCENT, MAX_SCORE_PERCENT)
        self.fuzzy_min_score.setSuffix("%")
        self.fuzzy_min_score.setToolTip(
            "Higher values reject weaker matches. The default is 50% of the query's score against itself."
        )
        self.fuzzy_min_score.setValue(search.min_score)
        self.fuzzy_require_all_terms = QCheckBox("Require every search term")
        self.fuzzy_require_all_terms.setToolTip("Allow fuzzy matches for each term, but reject results that skip an entire term.")
        self.fuzzy_require_all_terms.setChecked(search.require_all_terms)
        self.fuzzy_search.toggled.connect(self.fuzzy_min_score.setEnabled)
        self.fuzzy_search.toggled.connect(self.fuzzy_require_all_terms.setEnabled)
        self.fuzzy_search.setChecked(search.fuzzy)
        self.fuzzy_min_score.setEnabled(search.fuzzy)
        self.fuzzy_require_all_terms.setEnabled(search.fuzzy)
        search_form.addRow(self.fuzzy_search)
        search_form.addRow("Minimum fuzzy score", self.fuzzy_min_score)
        search_form.addRow(self.fuzzy_require_all_terms)
        layout.addRow(search_group)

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

    def search_options(self) -> SearchOptions:
        return SearchOptions(
            self.fuzzy_search.isChecked(), self.fuzzy_min_score.value(), self.fuzzy_require_all_terms.isChecked()
        )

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
