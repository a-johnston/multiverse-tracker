import re
from functools import lru_cache
from typing import Any, ClassVar, cast

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLineEdit,
    QMenu,
    QVBoxLayout,
    QWidget,
)

from multiverse_tracker.engine.snapshot import LocationGroup
from multiverse_tracker.session.protocol import SnapshotMsg
from multiverse_tracker.ui.keyboard import enable_enter_activation
from multiverse_tracker.ui.models import MATCH_POSITIONS, LogicModel, ModelIndex, Row, TrackerTable, refresh

CHECK_LOGIC = {
    LocationGroup.default: ("In logic", "in_logic"),
    LocationGroup.hinted: ("Hinted", "hinted"),
    LocationGroup.excluded: ("Excluded", "excluded"),
    LocationGroup.excluded_glitched: ("Excluded + glitched", "excluded_glitched"),
    LocationGroup.hinted_glitched: ("Hinted + glitched", "hinted_glitched"),
    LocationGroup.glitched: ("Glitched", "glitched"),
    LocationGroup.unconnected: ("Unconnected entrance", "unconnected"),
    LocationGroup.out_of_logic: ("Not in logic", None),
    LocationGroup.excluded_out_of_logic: ("Excluded · not in logic", None),
}


_NAME_WORD = re.compile(r"[^\s/:–—-]+")


@lru_cache(maxsize=8192)
def short_location_name(region: str, name: str) -> str:
    """Drop the leading words already shown in Region, but never leave an empty name."""
    prefix_end = 0
    for region_word, name_word in zip(_NAME_WORD.finditer(region), _NAME_WORD.finditer(name)):
        if region_word[0].casefold() != name_word[0].casefold():
            break
        prefix_end = name_word.end()
    return (name[prefix_end:].lstrip(" \t/:–—-") or name) if prefix_end else name


class ChecksModel(LogicModel):
    logic_column = 0
    filter_columns: ClassVar[dict[str, int]] = {"logic": 0, "group": 0, "region": 1, "location": 2}

    def logic_state(self, row: Row) -> tuple[str, str | None]:
        return CHECK_LOGIC[LocationGroup(row["group"])]

    def foreground(self, row: Row) -> str | None:
        return CHECK_LOGIC[LocationGroup(row["group"])][1]

    def display_value(self, row: Row, column: int) -> Any:
        if column == 2:
            return short_location_name(row["region"], row["name"])
        return super().display_value(row, column)

    def filter_value(self, row: Row, column: int) -> Any:
        return row["name"] if column == 2 else super().filter_value(row, column)

    def data(self, index: ModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        value = super().data(index, role)
        if index.isValid() and index.column() == 2:
            row = self.rows[index.row()]
            if role == Qt.ItemDataRole.ToolTipRole:
                return row["name"]
            if role == MATCH_POSITIONS and value:
                hidden = len(row["name"]) - len(short_location_name(row["region"], row["name"]))
                return tuple(p - hidden for p in value if p >= hidden)
        return value

    def sort_value(self, row: Row, column: int) -> Any:
        if column == 0:
            return LocationGroup(row["group"]).rank
        return super().sort_value(row, column)


class ChecksPane(QWidget):
    ignore_requested = Signal(int)
    explain_requested = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self._entries: list[Row] = []
        self.model = ChecksModel([("group", "Logic"), ("region", "Region"), ("name", "Location")])
        self.view = TrackerTable(self.model, ("", "A longer region name", "A longer location name"))
        self.view.setSortingEnabled(True)
        self.view.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter checks")
        self.filter.setToolTip('Search all columns or use logic:, region:, and location: (e.g. region:"Dark World").')
        self.filter.textChanged.connect(self.model.set_filter)
        self.hide_out_of_logic = QCheckBox("Hide out of logic")
        self.hide_out_of_logic.setChecked(True)
        self.hide_out_of_logic.setToolTip("Uncheck to show all unchecked, non-ignored locations.")
        self.hide_excluded = QCheckBox("Hide excluded")
        for checkbox in (self.hide_out_of_logic, self.hide_excluded):
            enable_enter_activation(checkbox)
        controls.addWidget(self.filter, 1)
        controls.addWidget(self.hide_out_of_logic)
        controls.addWidget(self.hide_excluded)
        layout.addLayout(controls)
        layout.addWidget(self.view)
        self.hide_excluded.toggled.connect(self._refresh)
        self.hide_out_of_logic.toggled.connect(self._refresh)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self._menu)

    def apply(self, msg: SnapshotMsg) -> None:
        self._entries = [*msg.entries, *msg.out_of_logic]
        self._refresh()

    def _refresh(self) -> None:
        hide_excluded = self.hide_excluded.isChecked()
        hide_out_of_logic = self.hide_out_of_logic.isChecked()
        rows = (
            row
            for row in self._entries
            if not (hide_excluded and row["group"].startswith("excluded"))
            and not (hide_out_of_logic and row["group"].endswith("out_of_logic"))
        )
        refresh(self.view, self.model, rows, lambda row: (row["id"], row["name"]))

    def selected(self) -> Row | None:
        index = self.view.currentIndex()
        return self.model.rows[index.row()] if index.isValid() else None

    def ignore_selected(self) -> None:
        row = self.selected()
        if row and row["id"] is not None:
            self.ignore_requested.emit(row["id"])

    def explain_selected(self) -> None:
        row = self.selected()
        if row:
            self.explain_requested.emit(row.get("base_name") or row["name"])

    def _menu(self, point: QPoint) -> None:
        index = self.view.indexAt(point)
        if not index.isValid():
            return
        self.view.selectRow(index.row())
        menu = QMenu(self)
        ignore = menu.addAction("Ignore", self.ignore_selected)
        ignore.setEnabled(cast(Row, self.selected())["id"] is not None)
        menu.addAction("Explain", self.explain_selected)
        menu.exec(self.view.viewport().mapToGlobal(point))
