"""Shared model-based views, with stable identity refreshes."""

from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any, ClassVar, cast

from PySide6.QtCore import QAbstractTableModel, QEvent, QModelIndex, QObject, QPersistentModelIndex, QPointF, QRect, Qt, QTimer
from PySide6.QtGui import QPainter, QPalette, QShowEvent, QTextCharFormat, QTextLayout
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QHeaderView,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionHeader,
    QStyleOptionViewItem,
    QTableView,
)

from multiverse_tracker.fuzzy import DEFAULT_SEARCH, SearchOptions
from multiverse_tracker.ui import theme
from multiverse_tracker.ui.table_filter import RowMatch, SearchText, TableFilter

# Qt roles and IPC rows contain heterogeneous, extensible values.
type Row = dict[str, Any]
type ModelIndex = QModelIndex | QPersistentModelIndex


MATCH_POSITIONS = Qt.ItemDataRole.UserRole + 1
LOGIC_COLOR = Qt.ItemDataRole.UserRole + 2


class RowsModel(QAbstractTableModel):
    filter_columns: ClassVar[dict[str, int]] = {}
    rank_filter_matches = False

    def __init__(self, columns: Sequence[tuple[str, str]], parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.columns = columns
        self.rows: list[Row] = []
        self._all_rows: list[Row] = []
        self._texts: list[SearchText] = []  # what the filter matches for each of _all_rows
        self._filtered: list[Row] = []  # _all_rows that pass the filter, in arrival order
        self._matches: dict[int, RowMatch] = {}
        self._tiebreak = list(range(len(columns)))
        self._query = ""
        self._search_options = DEFAULT_SEARCH
        self.sort_column: int | None = None
        self.sort_order = Qt.SortOrder.AscendingOrder

    def rowCount(self, parent: ModelIndex | None = None) -> int:
        return 0 if parent is not None and parent.isValid() else len(self.rows)

    def columnCount(self, parent: ModelIndex | None = None) -> int:
        return len(self.columns)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole) -> str | None:
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return self.columns[section][1]

    def data(self, index: ModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        if role == MATCH_POSITIONS:
            match = self._matches.get(id(row))
            return match.positions.get(index.column(), ()) if match else ()
        if role == Qt.ItemDataRole.DisplayRole:
            return self.display_value(row, index.column())
        if role == Qt.ItemDataRole.ToolTipRole:
            value = self.display_value(row, index.column())
            return None if value is None or value == "" else str(value)
        if role == Qt.ItemDataRole.EditRole:
            return row.get(self.columns[index.column()][0], "")
        if role == Qt.ItemDataRole.ForegroundRole:
            return theme.color(self.foreground(row))

    def foreground(self, row: Row) -> str | None:
        """The theme color a row's text is drawn in; None for the plain text color."""
        return None

    def display_value(self, row: Row, column: int) -> Any:
        return row.get(self.columns[column][0], "")

    def sort_value(self, row: Row, column: int) -> Any:
        return row.get(self.columns[column][0], "")

    # Filtering and ordering are separate passes: a new filter or new rows change which rows show, but
    # sorting and moving columns only reorder them, so they reuse the filtered rows.

    def set_tiebreak(self, order: list[int]) -> None:
        self._tiebreak = order
        self._order()

    def set_filter(self, query: str) -> None:
        self._query = query
        self._filter()

    def set_search_options(self, options: SearchOptions) -> None:
        if options != self._search_options:
            self._search_options = options
            if self._query.strip():
                self._filter()

    def replace(self, rows: Iterable[Row]) -> None:
        self._all_rows = list(rows)
        # Rows only change through here, so their filter text is built once per update rather than on
        # every keystroke.
        self._texts = [self.filter_text(row) for row in self._all_rows]
        self._filter()

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        self.sort_column, self.sort_order = column, order
        self._order()

    def filter_value(self, row: Row, column: int) -> Any:
        return self.display_value(row, column)

    def filter_text(self, row: Row) -> SearchText:
        return SearchText.from_fields(tuple(str(self.filter_value(row, c)) for c in range(len(self.columns))))

    def _filter(self) -> None:
        matcher = TableFilter(self._query, self.filter_columns, self._search_options)
        self._matches.clear()
        if matcher:
            self._filtered = []
            for row, text in zip(self._all_rows, self._texts, strict=True):
                hit = matcher.match(text)
                if hit is not None:
                    self._filtered.append(row)
                    self._matches[id(row)] = hit
        else:
            self._filtered = self._all_rows
        self._order(repaint_matches=True)

    def _order(self, repaint_matches: bool = False) -> None:
        # Always from the filtered rows in arrival order, so ties land the same however the user got
        # to this sort.
        rows = list(self._filtered)
        if self.rank_filter_matches and self._matches:
            rows.sort(key=lambda row: -self._matches[id(row)].score)
        elif self.sort_column is not None:
            column = self.sort_column
            # Stable sorts keep visual-order tiebreaks ascending even when the primary key is descending.
            rows.sort(key=lambda row: tuple(self.sort_value(row, c) for c in self._tiebreak if c != column))
            rows.sort(key=lambda row: self.sort_value(row, column), reverse=self.sort_order == Qt.SortOrder.DescendingOrder)
        if rows == self.rows:
            # The match can change without changing which rows are displayed or in what order.
            self.rows = rows
            if repaint_matches and rows:
                self.dataChanged.emit(self.index(0, 0), self.index(len(rows) - 1, len(self.columns) - 1), [MATCH_POSITIONS])
            return
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()


class LogicModel(RowsModel):
    logic_column: int

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole) -> str | None:
        if role == Qt.ItemDataRole.ToolTipRole and orientation == Qt.Orientation.Horizontal and section == self.logic_column:
            return self.columns[section][1]
        return super().headerData(section, orientation, role)

    def logic_state(self, row: Row) -> tuple[str, str | None]:
        raise NotImplementedError

    def display_value(self, row: Row, column: int) -> Any:
        return "" if column == self.logic_column else super().display_value(row, column)

    def filter_value(self, row: Row, column: int) -> Any:
        return self.logic_state(row)[0] if column == self.logic_column else super().filter_value(row, column)

    def data(self, index: ModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if (
            role in (Qt.ItemDataRole.ToolTipRole, Qt.ItemDataRole.AccessibleTextRole, LOGIC_COLOR)
            and index.isValid()
            and index.column() == self.logic_column
        ):
            label, color = self.logic_state(self.rows[index.row()])
            if role == LOGIC_COLOR:
                return theme.color(color)
            return label
        return super().data(index, role)


class TrackerCellDelegate(QStyledItemDelegate):
    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: ModelIndex) -> None:
        dot = index.data(LOGIC_COLOR)
        positions = index.data(MATCH_POSITIONS)
        if dot is not None or not positions or not index.data():
            super().paint(painter, option, index)
            if dot is not None:
                painter.save()
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setPen(option.palette.mid().color())
                painter.setBrush(dot)
                painter.drawEllipse(QPointF(option.rect.center()), 5, 5)
                painter.restore()
            return

        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        style = opt.widget.style() if opt.widget else QApplication.style()
        rect = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, opt, opt.widget)
        margin = style.pixelMetric(QStyle.PixelMetric.PM_FocusFrameHMargin, opt, opt.widget) + 1
        rect.adjust(margin, 0, -margin, 0)
        text = opt.fontMetrics.elidedText(opt.text, Qt.TextElideMode.ElideRight, rect.width())
        layout = QTextLayout(text, opt.font)
        underline = QTextCharFormat()
        underline.setUnderlineStyle(QTextCharFormat.UnderlineStyle.SingleUnderline)
        underline.setUnderlineColor(theme.COLORS["match"])
        formats = []
        offset = 0  # Qt indexes text by UTF-16 code units, whereas the matcher uses code points.
        for i, (original, visible) in enumerate(zip(opt.text, text)):
            if original != visible:
                break  # The ellipsis is not part of the match.
            length = 1 + (ord(visible) > 0xFFFF)
            if i in positions:
                span = QTextLayout.FormatRange()
                span.start, span.length, span.format = offset, length, underline
                formats.append(span)
            offset += length
        layout.setFormats(formats)
        opt.text = ""
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)
        layout.beginLayout()
        line = layout.createLine()
        if line.isValid():
            line.setLineWidth(rect.width())
        layout.endLayout()
        if line.isValid():
            selected = bool(opt.state & QStyle.StateFlag.State_Selected)
            painter.save()
            painter.setClipRect(rect, Qt.ClipOperation.IntersectClip)
            painter.setPen(opt.palette.color(QPalette.ColorRole.HighlightedText if selected else QPalette.ColorRole.Text))
            layout.draw(painter, QPointF(rect.x(), rect.y() + (rect.height() - line.height()) / 2))
            painter.restore()


class CompactHeader(QHeaderView):
    """Choose shorter display labels without changing the model's column names."""

    def __init__(self, labels: Mapping[int, str], parent: QTableView) -> None:
        super().__init__(Qt.Orientation.Horizontal, parent)
        self._labels = labels
        self.full_label_widths: dict[int, int] = {}
        self.setSectionsClickable(True)
        self.setHighlightSections(True)

    def initStyleOptionForIndex(self, option: QStyleOptionHeader, logicalIndex: int) -> None:
        super().initStyleOptionForIndex(option, logicalIndex)
        if short := self._labels.get(logicalIndex):
            width = self.sectionSize(logicalIndex)
            if width < self.full_label_widths.get(logicalIndex, 0):
                option.text = short
                return
            # Qt hasn't set the paint rectangle yet. Give the style the section size
            # so its text area accounts for padding and any sort indicator.
            option.rect = QRect(0, 0, width, self.height())
            text_width = self.style().subElementRect(QStyle.SubElement.SE_HeaderLabel, option, self).width()
            if option.fontMetrics.horizontalAdvance(option.text) > text_width:
                option.text = short


class TrackerTable(QTableView):
    """Fit readable defaults on first show; then leave widths alone until asked."""

    _logic_sort_padding = 12

    def __init__(self, model: RowsModel, samples: Sequence[str] = (), *, compact_labels: Mapping[str, str] | None = None) -> None:
        super().__init__()
        short = compact_labels or {}
        self._short_labels = {i: short[key] for i, (key, _) in enumerate(model.columns) if key in short}
        self._logic_column = model.logic_column if isinstance(model, LogicModel) else None
        self._last_fitted_logic_width: int | None = None
        self._prefer_compact_logic = False
        if self._logic_column is not None:
            self._short_labels.setdefault(self._logic_column, "L")
        if self._short_labels:
            self.setHorizontalHeader(CompactHeader(self._short_labels, self))
        self.setModel(model)
        if isinstance(model, LogicModel):
            self.setItemDelegate(TrackerCellDelegate(self))
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setTabKeyNavigation(False)  # Tab moves between controls; arrows move within the table.
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        header = self.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setSectionsMovable(True)
        header.sectionMoved.connect(lambda *_: model.set_tiebreak([header.logicalIndex(i) for i in range(header.count())]))
        header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header.customContextMenuRequested.connect(lambda _: self.fit_columns())
        header.setToolTip("Right-click to fit columns to the pane. Drag column dividers to resize manually.")
        self._samples = samples
        self._measure()
        self._initial_fit = True
        self._use_defaults()

    def _measure(self) -> None:
        header = self.horizontalHeader()
        metrics, columns, samples = header.fontMetrics(), cast("RowsModel", self.model()).columns, self._samples

        def minimum(label: str) -> int:
            return max(header.minimumSectionSize(), metrics.horizontalAdvance(label) + 16)

        self._minimums = [minimum(label) for _, label in columns]
        self._compact_minimums = [minimum(self._short_labels.get(i, label)) for i, (_, label) in enumerate(columns)]
        self._defaults = [
            max(self._minimums[i], metrics.horizontalAdvance(samples[i] if i < len(samples) else label) + 26)
            for i, (_, label) in enumerate(columns)
        ]
        if (logic := self._logic_column) is not None:
            self._defaults[logic] = self._minimums[logic] + self._logic_sort_padding
            # A compact logic section always shows L, even if Logic would barely fit
            # when the sort arrow is on another column.
            assert isinstance(header, CompactHeader)
            header.full_label_widths[logic] = self._defaults[logic]
            header.viewport().update()

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            # Row heights and column minimums were measured with the old font, and Qt only measures rows
            # again on a style change. This is its own measure: room for a line of text, or the style's default.
            rows = self.verticalHeader()
            style_default = self.style().pixelMetric(QStyle.PixelMetric.PM_HeaderDefaultSectionSizeVertical, None, rows)
            rows.setDefaultSectionSize(max(rows.minimumSectionSize(), style_default))
            self._measure()

    def _use_defaults(self) -> None:
        for index, width in enumerate(self._defaults):
            self.setColumnWidth(index, width)

    def restore_header(self, state: bytes) -> None:
        header = self.horizontalHeader()
        if header.restoreState(state):
            self._last_fitted_logic_width = None
            if header.stretchLastSection():
                # Old Hints/Checks headers gave the last column all extra space. Keep order and sort, not those widths.
                header.setStretchLastSection(False)
                self._use_defaults()
            else:
                self._initial_fit = False
            if self._logic_column is not None:
                # Older layouts locked this section, but it can now be resized manually.
                header.setSectionResizeMode(self._logic_column, QHeaderView.ResizeMode.Interactive)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if self._initial_fit:
            QTimer.singleShot(0, self, self._fit_on_show)

    def _fit_on_show(self) -> None:
        if self.isVisible() and self._initial_fit:
            self._initial_fit = False
            self.fit_columns()

    def fit_columns(self) -> None:
        """Scale visible, adjustable columns to the viewport, leaving action columns alone."""
        header = self.horizontalHeader()
        available = self.viewport().width()
        widths = {}
        for visual in range(header.count()):
            index = header.logicalIndex(visual)
            if self.isColumnHidden(index) or index == self._logic_column:
                continue
            if header.sectionResizeMode(index) == QHeaderView.ResizeMode.Interactive:
                widths[index] = max(1, header.sectionSize(index))
            else:
                available -= header.sectionSize(index)
        full_minimum = sum(self._minimums[i] for i in widths)
        if (logic := self._logic_column) is not None and not self.isColumnHidden(logic):
            # A manual narrow width is a preference; an automatic fit to a narrow pane isn't.
            full_width = self._defaults[logic]
            current = header.sectionSize(logic)
            if current != self._last_fitted_logic_width:
                self._prefer_compact_logic = current < full_width
            compact = self._prefer_compact_logic or available < full_width + sum(self._defaults[i] for i in widths)
            width = self._compact_minimums[logic] + self._logic_sort_padding if compact else full_width
            header.resizeSection(logic, width)
            self._last_fitted_logic_width = header.sectionSize(logic)
            available -= self._last_fitted_logic_width
        minimums = self._minimums if available >= full_minimum else self._compact_minimums
        available = max(available, sum(minimums[i] for i in widths))
        # Pin columns that would be too narrow before scaling the rest (or scroll if even the minima don't fit).
        while widths:
            total = sum(widths.values())
            small = [i for i, width in widths.items() if width * available < minimums[i] * total]
            if not small:
                cumulative = previous = 0
                for i, width in widths.items():
                    cumulative += width * available
                    edge = cumulative // total
                    header.resizeSection(i, edge - previous)
                    previous = edge
                break
            for i in small:
                header.resizeSection(i, minimums[i])
                available -= minimums[i]
                del widths[i]


def refresh(view: QTableView, model: RowsModel, rows: Iterable[Row], identity: Callable[[Row], object]) -> None:
    selected = view.currentIndex()
    key = identity(model.rows[selected.row()]) if selected.isValid() else None
    scroll = view.verticalScrollBar().value()
    model.replace(rows)
    if key is not None:
        for i, row in enumerate(model.rows):
            if identity(row) == key:
                view.selectRow(i)
                break
    view.verticalScrollBar().setValue(scroll)
