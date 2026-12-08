from os.path import expanduser
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFontDatabase, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from multiverse_tracker import theme
from multiverse_tracker.ap.bootstrap import APPROVED
from multiverse_tracker.ap.install import InstallError, resolve_runtime
from multiverse_tracker.fuzzy import DEFAULT_SEARCH, MAX_SCORE_PERCENT, MIN_SCORE_PERCENT, SearchOptions
from multiverse_tracker.theme import DEFAULT_APPEARANCE, Appearance
from multiverse_tracker.ui import theme as ui_theme

_AUTO_DETECT = "Auto-detect"


def choose_folder(parent: QWidget, title: str, start: str = "") -> str:
    """Show the platform's folder picker; returns "" when cancelled."""
    path = Path(expanduser(start)).absolute() if start else Path.home()
    directory = next((p for p in (path, *path.parents) if p.is_dir()), Path.home())
    return QFileDialog.getExistingDirectory(parent, title, str(directory))


def _is_folder(folder: str) -> bool:
    try:
        return bool(folder) and Path(folder).is_dir()
    except OSError:
        return False


def _swatch(color: str) -> QIcon:
    pixmap = QPixmap(14, 14)
    pixmap.fill(QColor(color))
    painter = QPainter(pixmap)
    painter.setPen(QColor("#808080"))  # Keeps a swatch visible when it matches the button.
    painter.drawRect(0, 0, 13, 13)
    painter.end()
    return QIcon(pixmap)


class SettingsDialog(QDialog):
    appearance_changed = Signal(object)  # Appearance, on every change, so the window can preview it.

    def __init__(
        self,
        parent: QWidget | None,
        archipelago_dir: str,
        players_dir: str,
        search: SearchOptions = DEFAULT_SEARCH,
        appearance: Appearance = DEFAULT_APPEARANCE,
        *,
        release: str = "",
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.tabs = QTabWidget()
        self.tabs.addTab(self._general_page(archipelago_dir, players_dir, search, release), "General")
        self.tabs.addTab(self._appearance_page(appearance), "Appearance")
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)
        layout.addWidget(box)
        self.resize(560, self.sizeHint().height())

    def _general_page(self, archipelago_dir: str, players_dir: str, search: SearchOptions, release: str) -> QWidget:
        page = QWidget()
        layout = QFormLayout(page)
        self.ap_download_help = QLabel('<a href="https://github.com/ArchipelagoMW/Archipelago/releases">Download Archipelago</a>')
        self.ap_download_help.setTextFormat(Qt.TextFormat.RichText)
        self.ap_download_help.setTextInteractionFlags(
            Qt.TextInteractionFlag.LinksAccessibleByMouse | Qt.TextInteractionFlag.LinksAccessibleByKeyboard
        )
        self.ap_download_help.setOpenExternalLinks(True)
        self.ap_download_help.setWordWrap(True)
        layout.addRow(self.ap_download_help)

        self.archipelago = QLineEdit(archipelago_dir)
        browse = QPushButton("Browse")
        browse.clicked.connect(self.browse_archipelago)
        row = QHBoxLayout()
        row.addWidget(self.archipelago)
        row.addWidget(browse)
        layout.addRow("Archipelago data folder", row)

        self.release = QComboBox()
        self.release.setEditable(True)
        self.release.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.release.addItem(_AUTO_DETECT)
        self.release.addItems(sorted(APPROVED, key=lambda v: tuple(map(int, v.split("."))), reverse=True))
        if release:
            self.release.setCurrentIndex(self.release.findText(release))
            self.release.setEditText(release)
        self.release.setToolTip(
            "Choose the release the tracker runs, or type another release tag. Your data folder stays the same."
        )
        layout.addRow("Archipelago release", self.release)
        self.archipelago_status = QLabel()
        self.archipelago_status.setTextFormat(Qt.TextFormat.PlainText)
        self.archipelago_status.setWordWrap(True)
        layout.addRow(self.archipelago_status)

        self.players = QLineEdit(players_dir)
        browse = QPushButton("Browse")
        browse.clicked.connect(self.browse_players)
        row = QHBoxLayout()
        row.addWidget(self.players)
        row.addWidget(browse)
        layout.addRow("Players folder (optional)", row)

        self.open_data_button = QPushButton("Open data folder")
        self.open_data_button.clicked.connect(lambda: self._open_folder(self.archipelago_dir()))
        self.open_players_button = QPushButton("Open Players folder")
        self.open_players_button.clicked.connect(lambda: self._open_folder(self._players_folder()))
        actions = QHBoxLayout()
        actions.addStretch()
        actions.addWidget(self.open_data_button)
        actions.addWidget(self.open_players_button)
        layout.addRow(actions)

        self.archipelago.textChanged.connect(self._archipelago_changed)
        self.release.currentTextChanged.connect(self._validate_archipelago)
        self.players.textChanged.connect(self._players_changed)
        self._archipelago_changed()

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
        return page

    def _appearance_page(self, appearance: Appearance) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        form = QFormLayout()
        layout.addLayout(form)
        self._changes = {base: dict(colors) for base, colors in appearance.colors.items()}

        self.theme = QComboBox()
        for mode, label in theme.MODES.items():
            self.theme.addItem(label, mode)
        self.theme.setCurrentIndex(max(0, self.theme.findData(appearance.theme)))
        self.theme.setToolTip("Each theme keeps its own color changes.")
        form.addRow("Theme", self.theme)

        self.font_family = QComboBox()
        self.font_family.addItem("Default", "")
        for family in QFontDatabase.families():
            self.font_family.addItem(family, family)
        if appearance.font_family and self.font_family.findData(appearance.font_family) < 0:
            self.font_family.addItem(appearance.font_family, appearance.font_family)  # Saved but not installed.
        self.font_family.setCurrentIndex(max(0, self.font_family.findData(appearance.font_family)))
        self.font_size = QComboBox()
        self.font_size.addItem(f"Default ({ui_theme.default_font_size()} pt)", 0)
        for size in sorted({*theme.FONT_SIZES, appearance.font_size} - {0}):
            self.font_size.addItem(f"{size} pt", size)
        self.font_size.setCurrentIndex(self.font_size.findData(appearance.font_size))
        fonts = QHBoxLayout()
        fonts.addWidget(self.font_family, 1)
        fonts.addWidget(self.font_size)
        form.addRow("Font", fonts)

        self.colors_group = QGroupBox()
        grid = QGridLayout(self.colors_group)
        self.color_buttons: dict[str, QToolButton] = {}
        self.reset_buttons: dict[str, QToolButton] = {}
        sections = [("Interface", theme.INTERFACE_COLORS), ("Status", theme.STATUS_COLORS)]
        row = 0
        for title, names in sections:
            heading = QLabel(f"<b>{title}</b>")
            grid.addWidget(heading, row, 0, 1, 6)
            row += 1
            for i, (name, label) in enumerate(names.items()):
                column = 3 * (i % 2)
                button = QToolButton()
                button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
                button.setMinimumWidth(button.fontMetrics().horizontalAdvance("#dddddd") + 36)
                button.setToolTip(f"Choose the {label.lower()} color")
                button.clicked.connect(lambda _=False, name=name: self._choose(name))
                reset = QToolButton()
                reset.setText("↺")
                reset.setToolTip("Use the theme's color")
                reset.clicked.connect(lambda _=False, name=name: self._set(name, None))
                grid.addWidget(QLabel(label), row + i // 2, column)
                grid.addWidget(button, row + i // 2, column + 1)
                grid.addWidget(reset, row + i // 2, column + 2)
                self.color_buttons[name], self.reset_buttons[name] = button, reset
            row += (len(names) + 1) // 2
        grid.setColumnStretch(2, 1)
        self.reset_colors = QPushButton("Reset all colors")
        self.reset_colors.clicked.connect(self._reset_all)
        grid.addWidget(self.reset_colors, row, 0, 1, 6, Qt.AlignmentFlag.AlignRight)
        layout.addWidget(self.colors_group)
        layout.addStretch()

        self.theme.currentIndexChanged.connect(self._changed)
        self.font_family.currentIndexChanged.connect(self._changed)
        self.font_size.currentIndexChanged.connect(self._changed)
        self._show_colors()
        return page

    def show_appearance(self) -> None:
        self.tabs.setCurrentIndex(1)

    def editing_base(self) -> str:
        """The theme whose colors the dialog shows: the chosen one, or the system's."""
        return self.appearance().base(ui_theme.system_base())

    def appearance(self) -> Appearance:
        changes = {base: dict(colors) for base, colors in self._changes.items() if colors}
        return Appearance(self.theme.currentData(), changes, self.font_family.currentData(), self.font_size.currentData())

    def _choose(self, name: str) -> None:
        base = self.editing_base()
        current = theme.resolve(base, self._changes.get(base))[name]
        label = theme.EDITABLE[name]
        picked = QColorDialog.getColor(QColor(current), self, f"{label} color ({theme.MODES[base]})")
        if picked.isValid():
            self._set(name, picked.name())

    def _set(self, name: str, value: str | None) -> None:
        base = self.editing_base()
        changes = self._changes.setdefault(base, {})
        if value is None or value == theme.base_colors(base)[name]:
            changes.pop(name, None)
        else:
            changes[name] = value
        self._changed()

    def _reset_all(self) -> None:
        self._changes.pop(self.editing_base(), None)
        self._changed()

    def _changed(self) -> None:
        self._show_colors()
        self.appearance_changed.emit(self.appearance())

    def _show_colors(self) -> None:
        base = self.editing_base()
        changes = self._changes.get(base, {})
        colors = theme.resolve(base, changes)
        system = " (from the system)" if self.theme.currentData() == "system" else ""
        self.colors_group.setTitle(f"{theme.MODES[base]} theme colors{system}")
        for name, button in self.color_buttons.items():
            button.setIcon(_swatch(colors[name]))
            button.setText(colors[name])
            self.reset_buttons[name].setEnabled(name in changes)
        self.reset_colors.setEnabled(bool(changes))

    def _archipelago_changed(self) -> None:
        folder = self.archipelago_dir()
        self.players.setPlaceholderText(str(Path(folder) / "Players") if folder else "")
        self.open_data_button.setEnabled(_is_folder(folder))
        self._players_changed()
        self._validate_archipelago()

    def _players_changed(self) -> None:
        self.open_players_button.setEnabled(_is_folder(self._players_folder()))

    def _players_folder(self) -> str:
        return self.players_dir() or self.players.placeholderText()

    def archipelago_dir(self) -> str:
        return expanduser(self.archipelago.text())

    def archipelago_release(self) -> str:
        text = self.release.currentText().strip()
        return "" if text == _AUTO_DETECT else text

    def players_dir(self) -> str:
        return expanduser(self.players.text())

    def search_options(self) -> SearchOptions:
        return SearchOptions(
            self.fuzzy_search.isChecked(), self.fuzzy_min_score.value(), self.fuzzy_require_all_terms.isChecked()
        )

    def _validate_archipelago(self, *, required: bool = False) -> bool:
        folder = self.archipelago_dir()
        if not folder:
            self.archipelago_status.setText("Choose an Archipelago data folder." if required else "")
            return False
        release = self.archipelago_release()
        try:
            _, version = resolve_runtime(folder, release)
        except InstallError as e:
            hint = " Choose an Archipelago release if this is your data folder." if not release and _is_folder(folder) else ""
            self.archipelago_status.setText(f"{e}{hint}")
            return False
        self.archipelago_status.setText(f"{'Using' if release else 'Detected'} Archipelago {version}")
        return True

    def accept(self) -> None:
        if not self._validate_archipelago(required=True):
            self.tabs.setCurrentIndex(0)
            return
        super().accept()

    def browse_archipelago(self) -> None:
        path = choose_folder(self, "Archipelago data folder", self.archipelago_dir())
        if path:
            self.archipelago.setText(path)

    def browse_players(self) -> None:
        path = choose_folder(self, "Players folder", self._players_folder())
        if path:
            self.players.setText(path)

    def _open_folder(self, folder: str) -> None:
        if not _is_folder(folder) or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(folder).absolute()))):
            QMessageBox.warning(self, "Could not open folder", "The selected folder could not be opened in your file manager.")
