import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QContextMenuEvent, QWheelEvent
from PySide6.QtWidgets import QApplication, QComboBox, QHeaderView, QMenu, QStyleOptionHeader

from multiverse_tracker.engine.snapshot import LocationGroup
from multiverse_tracker.session import protocol as p
from multiverse_tracker.ui.checks_pane import ChecksPane, short_location_name
from multiverse_tracker.ui.console_pane import ConsolePane
from multiverse_tracker.ui.hints_pane import HintsPane
from multiverse_tracker.ui.models import LOGIC_COLOR, MATCH_POSITIONS
from multiverse_tracker.ui.status_strip import StatusStrip


def snapshot(n=500):
    return p.SnapshotMsg(
        [{"id": i, "name": f"Location {i}", "region": "Region", "group": "default"} for i in range(n)],
        {"checked": 1, "total": 501, "in_logic": n},
        "no",
    )


def test_refresh_keeps_scroll_selection_and_groups(qtbot):
    pane = ChecksPane()
    qtbot.addWidget(pane)
    pane.resize(500, 300)
    pane.show()
    pane.apply(snapshot())
    pane.view.selectRow(250)
    selected_id = pane.model.rows[250]["id"]
    pane.view.verticalScrollBar().setValue(200)
    pane.apply(snapshot(499))
    assert pane.view.verticalScrollBar().value() == 200
    assert pane.model.rows[pane.view.currentIndex().row()]["id"] == selected_id
    msg = snapshot(0)
    msg.entries.extend(
        [
            {"id": 1, "name": "Z", "region": "R", "group": "glitched"},
            {"id": 2, "name": "A", "region": "R", "group": "hinted"},
        ]
    )
    pane.apply(msg)
    assert pane.model.rows[0]["group"] is LocationGroup.hinted


def test_checks_actions_emit_ids(qtbot):
    pane = ChecksPane()
    qtbot.addWidget(pane)
    pane.apply(snapshot(1))
    pane.view.selectRow(0)
    with qtbot.waitSignal(pane.ignore_requested) as signal:
        pane.ignore_selected()
    assert signal.args == [0]
    with qtbot.waitSignal(pane.explain_requested) as signal:
        pane.explain_selected()
    assert signal.args == ["Location 0"]


def test_checks_filter_grows_with_the_pane(qtbot):
    pane = ChecksPane()
    qtbot.addWidget(pane)
    pane.resize(600, 250)
    pane.show()
    width = pane.filter.width()
    pane.resize(pane.width() + 200, pane.height())
    assert pane.filter.width() == width + 200


def test_checks_tooltips_show_full_location_and_region(qtbot):
    pane = ChecksPane()
    qtbot.addWidget(pane)
    msg = snapshot(1)
    region = "A long region name that won't fit in a narrow column"
    location = "A long location name that won't fit either"
    msg.entries[0].update(region=region, name=location)
    pane.apply(msg)
    assert [pane.model.index(0, col).data(Qt.ItemDataRole.ToolTipRole) for col in range(3)] == ["In logic", region, location]


def test_checks_shorten_the_display_but_keep_the_full_name_for_search_and_commands(qtbot):
    pane = ChecksPane()
    qtbot.addWidget(pane)
    msg = snapshot(1)
    full_name = "Fire Temple Near Boss Chest"
    msg.entries[0].update(region="Fire Temple Near Boss Room", name=full_name)
    pane.apply(msg)
    pane.filter.setText('location:"Fire Temple Near Boss Chest"')
    index = pane.model.index(0, 2)
    assert index.data() == "Chest"
    assert index.data(Qt.ItemDataRole.ToolTipRole) == full_name
    assert index.data(MATCH_POSITIONS) == (0, 1, 2, 3, 4)
    pane.view.selectRow(0)
    with qtbot.waitSignal(pane.explain_requested) as signal:
        pane.explain_selected()
    assert signal.args == [full_name]
    assert short_location_name("Fire Temple", "Fire Temple") == "Fire Temple"
    assert short_location_name("Fire Temple", "fire temple: Map Chest") == "Map Chest"
    assert short_location_name("Fire Temple Boss Room", "Fire Temple Bosskey Chest") == "Bosskey Chest"


def test_hints_tooltips_show_full_labels(qtbot):
    pane = HintsPane()
    qtbot.addWidget(pane)
    item = "An item with a very long name that gets cut off in a narrow column"
    location = "A location with an equally long name"
    pane.apply(p.Hints([{**hint(item=item, status=10), "location_name": location}]))
    tips = [pane.model.index(0, col).data(Qt.ItemDataRole.ToolTipRole) for col in range(6)]
    assert tips == ["Bob", "Alice", "No priority", "In logic", location, item]


def test_hint_context_menu_copies_the_clicked_row_as_a_sentence(qtbot):
    pane = HintsPane()
    qtbot.addWidget(pane)
    pane.show()
    item = "A lantern with a long name"
    location = "A tower with an even longer name"
    pane.apply(
        p.Hints([hint(), {**hint("Zoe", item), "player_name": "Adam", "location_name": location, "can_edit_priority": True}])
    )
    pane.view.selectRow(0)
    pane.view.setColumnWidth(5, 50)
    combo = pane.view.indexWidget(pane.model.index(1, 2))
    assert isinstance(combo, QComboBox)
    point = combo.rect().center()
    event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, point, combo.mapToGlobal(point))
    QApplication.sendEvent(combo, event)
    menu = pane.view.findChild(QMenu)
    assert menu is not None and menu.isVisible()
    (action,) = menu.actions()
    assert action.text() == "Copy row"
    action.trigger()
    menu.hide()
    assert QApplication.clipboard().text() == f"Adam's {item} is at Zoe's {location}"


def test_hint_priority_dropdown_is_visible_only_for_editable_unfound_hints(qtbot):
    pane = HintsPane()
    qtbot.addWidget(pane)
    pane.show()
    own = {**hint(), "location": 123, "finding_player": 2, "can_edit_priority": True}
    other = {**hint("Carol"), "location": 456, "can_edit_priority": False}
    found = {**hint("Dave", status=40), "location": 789, "can_edit_priority": True}
    pane.apply(p.Hints([own, other, found]))
    index = pane.model.index(0, 2)
    combo = pane.view.indexWidget(index)
    assert isinstance(combo, QComboBox) and combo.isVisible()
    assert combo.findData(40) == -1
    combo.setCurrentIndex(combo.findData(30))
    with qtbot.waitSignal(pane.status_changed) as signal:
        combo.activated.emit(combo.currentIndex())
    assert signal.args == [2, 123, 30]
    assert combo.currentData() == 0  # Wait for the server to confirm.
    for i in (1, 2):
        readonly = pane.model.index(i, 2)
        assert not (readonly.flags() & Qt.ItemFlag.ItemIsEditable)
        assert not pane.model.setData(readonly, 30)
        assert pane.view.indexWidget(readonly) is None

    pane.apply(p.Hints([{**own, "status": 30}, other, found]))
    pane.model.sort(0, Qt.SortOrder.DescendingOrder)
    confirmed = pane.view.indexWidget(pane.model.index(2, 2))
    assert isinstance(confirmed, QComboBox) and confirmed.currentData() == 30
    pane.disable_priority_editing()
    assert pane.model.index(2, 2).data() == "Priority"
    assert pane.view.indexWidget(pane.model.index(2, 2)) is None


def test_hint_priority_can_be_changed_from_the_selected_row(qtbot):
    pane = HintsPane()
    qtbot.addWidget(pane)
    pane.apply(
        p.Hints([{**hint(), "can_edit_priority": True}, hint("Carol"), {**hint("Dave", status=40), "can_edit_priority": True}])
    )
    pane.show()
    pane.activateWindow()
    qtbot.waitUntil(pane.isActiveWindow)
    pane.view.setFocus()
    pane.view.selectRow(0)
    combo = pane.view.indexWidget(pane.model.index(0, 2))
    assert isinstance(combo, QComboBox)
    for key, modifiers in (
        (Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier),
        (Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier),
        (Qt.Key.Key_Enter, Qt.KeyboardModifier.KeypadModifier),
    ):
        qtbot.keyClick(pane.view, key, modifiers)
        assert combo.view().isVisible()
        qtbot.keyClick(combo.view(), Qt.Key.Key_Escape)
        assert not combo.view().isVisible() and pane.view.hasFocus()

        qtbot.keyClick(pane.view, key, modifiers)
        qtbot.keyClick(combo.view(), Qt.Key.Key_Down)
        with qtbot.waitSignal(pane.status_changed) as signal:
            qtbot.keyClick(combo.view(), key, modifiers)
        assert signal.args == [1, 1, 10]
        assert not combo.view().isVisible() and pane.view.hasFocus()

    for row in (1, 2):
        qtbot.keyClick(pane.view, Qt.Key.Key_Down)
        assert pane.view.currentIndex().row() == row
        qtbot.keyClick(pane.view, Qt.Key.Key_Return)
        assert QApplication.activePopupWidget() is None


def test_hint_priority_dropdown_ignores_wheel_events(qtbot):
    pane = HintsPane()
    qtbot.addWidget(pane)
    pane.show()
    pane.apply(p.Hints([{**hint(status=10), "can_edit_priority": True}]))
    combo = pane.view.indexWidget(pane.model.index(0, 2))
    assert isinstance(combo, QComboBox)
    combo.setFocus()
    pos = combo.rect().center()
    event = QWheelEvent(
        QPointF(pos),
        QPointF(combo.mapToGlobal(pos)),
        QPoint(),
        QPoint(0, -120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    with qtbot.assertNotEmitted(pane.status_changed):
        QApplication.sendEvent(combo, event)
    assert combo.currentData() == 10
    assert not event.isAccepted()


def test_tiebreak_follows_visual_order(qtbot):
    from multiverse_tracker.ui.models import RowsModel, TrackerTable

    model = RowsModel([("a", "A"), ("b", "B"), ("c", "C")])
    view = TrackerTable(model)
    qtbot.addWidget(view)
    model.replace([{"a": 1, "b": "Z", "c": "A"}, {"a": 1, "b": "A", "c": "Z"}])
    model.sort(0)
    assert model.rows[0]["b"] == "A"
    view.horizontalHeader().moveSection(2, 1)
    assert model.rows[0]["c"] == "A"
    assert view.horizontalHeader().sectionsMovable()


def test_hint_columns_fit_on_show_and_right_click_without_losing_proportions(qtbot):
    pane = HintsPane()
    qtbot.addWidget(pane)
    pane.resize(950, 400)
    pane.show()
    view = pane.view
    header = view.horizontalHeader()
    qtbot.waitUntil(lambda: header.length() == view.viewport().width())
    assert view.columnWidth(5) < view.viewport().width() / 3  # Item doesn't take all spare room.
    view.setColumnWidth(0, 180)
    before = [view.columnWidth(i) for i in range(header.count())]
    pane.resize(1250, 400)
    assert [view.columnWidth(i) for i in range(header.count())] == before

    point = QPoint(30, 8)
    event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, point, header.viewport().mapToGlobal(point))
    QApplication.sendEvent(header.viewport(), event)
    after = [view.columnWidth(i) for i in range(header.count())]
    assert sum(after) == view.viewport().width()
    assert after[3] == before[3]
    ratio = (sum(after) - after[3]) / (sum(before) - before[3])
    assert all(abs(after[i] - before[i] * ratio) <= 1 for i in (0, 1, 2, 4, 5))


@pytest.mark.parametrize(("pane_type", "narrow_width"), [(ChecksPane, 325), (HintsPane, 420)])
def test_logic_header_shortens_during_manual_resize_and_fit(qtbot, pane_type, narrow_width):
    pane = pane_type()
    qtbot.addWidget(pane)
    pane.resize(narrow_width, 350)
    pane.show()
    view = pane.view
    header = view.horizontalHeader()
    logic = pane.model.logic_column
    other = (logic + 1) % header.count()
    view.sortByColumn(other, Qt.SortOrder.AscendingOrder)

    def label():
        option = QStyleOptionHeader()
        header.initStyleOption(option)
        header.initStyleOptionForIndex(option, logic)
        return option.text

    def fit():
        header.customContextMenuRequested.emit(QPoint())
        assert header.length() == view.viewport().width()

    qtbot.waitUntil(lambda: header.length() == view.viewport().width())
    compact_width = view.columnWidth(logic)
    assert label() == "L"
    view.sortByColumn(logic, Qt.SortOrder.AscendingOrder)
    fit()
    assert label() == "L" and view.columnWidth(logic) == compact_width
    assert pane.model.headerData(logic, Qt.Orientation.Horizontal, Qt.ItemDataRole.ToolTipRole) == "Logic"

    pane.resize(950, 350)
    fit()
    full_width = view.columnWidth(logic)
    assert label() == "Logic" and full_width > compact_width

    # The switch is at the preferred width, not just where the glyphs stop fitting.
    view.sortByColumn(other, Qt.SortOrder.AscendingOrder)
    assert header.sectionResizeMode(logic) == QHeaderView.ResizeMode.Interactive
    view.setColumnWidth(logic, full_width - 1)
    assert label() == "L"
    before = sum(view.columnWidth(i) for i in range(header.count()) if i != logic)
    fit()
    fit()  # Re-fitting must not undo a user's choice to keep Logic short.
    assert view.columnWidth(logic) == compact_width and label() == "L"
    assert header.length() - compact_width == before + full_width - compact_width

    view.setColumnWidth(logic, full_width)
    fit()
    assert label() == "Logic" and view.columnWidth(logic) == full_width


def test_legacy_header_keeps_order_but_not_stretched_widths(qtbot):
    legacy = HintsPane()
    pane = HintsPane()
    qtbot.addWidget(legacy)
    qtbot.addWidget(pane)
    header = legacy.view.horizontalHeader()
    header.moveSection(5, 1)
    header.setStretchLastSection(True)
    header.resizeSection(5, 700)
    header.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
    header.resizeSection(3, 200)
    pane.view.restore_header(bytes(header.saveState().data()))
    pane.resize(950, 400)
    pane.show()
    restored = pane.view.horizontalHeader()
    qtbot.waitUntil(lambda: restored.length() == pane.view.viewport().width())
    assert restored.logicalIndex(1) == 5 and not restored.stretchLastSection()
    assert pane.view.columnWidth(5) < pane.view.viewport().width() / 3
    assert pane.view.columnWidth(3) < 75
    assert restored.sectionResizeMode(3) == QHeaderView.ResizeMode.Interactive


def test_descending_only_flips_clicked_column():
    from multiverse_tracker.ui.models import RowsModel

    model = RowsModel([("a", "A"), ("b", "B")])
    model.replace([{"a": 1, "b": "Z"}, {"a": 2, "b": "Z"}, {"a": 2, "b": "A"}])
    model.sort(0, Qt.SortOrder.DescendingOrder)
    assert [(r["a"], r["b"]) for r in model.rows] == [(2, "A"), (2, "Z"), (1, "Z")]


def hint(finder="Bob", item="Lantern", status=0):
    return {
        "location": 1,
        "finding_player": 1,
        "finder_name": finder,
        "player_name": "Alice",
        "item_name": item,
        "status": status,
        "found": status == 40,
        "logic": "In logic",
        "location_name": "Tower",
    }


def test_priority_sorts_by_meaning(qtbot):
    pane = HintsPane()
    qtbot.addWidget(pane)
    pane.apply(p.Hints([hint(status=s) for s in (0, 10, 20, 30, 40)]))
    pane.model.sort(2)
    assert [r["status"] for r in pane.model.rows] == [30, 0, 10, 20, 40]


def test_filter_fuzzy_across_columns(qtbot):
    pane = HintsPane()
    qtbot.addWidget(pane)
    pane.apply(p.Hints([hint("Bob", "Lantern"), hint("Zoe", "Key"), hint("Bob", "Book")]))
    pane.model.sort(5)
    pane.filter.setText("bob lant")
    assert [(r["finder_name"], r["item_name"]) for r in pane.model.rows] == [("Bob", "Lantern")]
    pane.filter.clear()
    assert [r["item_name"] for r in pane.model.rows] == ["Book", "Key", "Lantern"]
    pane.filter.setText("unspec")  # display text, not the integer priority value
    assert len(pane.model.rows) == 3


def test_hint_filter_ranks_by_score_regardless_of_sort_or_column_order(qtbot):
    pane = HintsPane()
    qtbot.addWidget(pane)
    pane.apply(p.Hints([hint("Zed", "Cave Map"), hint("Amy", "Cve Map"), hint("Bob", "Lantern")]))
    assert [r["finder_name"] for r in pane.model.rows] == ["Amy", "Bob", "Zed"]
    pane.filter.setText("item:cave")
    pane.view.horizontalHeader().moveSection(5, 0)
    pane.model.sort(0)
    assert [r["finder_name"] for r in pane.model.rows] == ["Zed", "Amy"]
    assert pane.model.index(0, 5).data(MATCH_POSITIONS) == (0, 1, 2, 3)
    assert pane.model.index(1, 5).data(MATCH_POSITIONS) == (0, 1, 2)
    pane.filter.clear()
    assert [r["finder_name"] for r in pane.model.rows] == ["Amy", "Bob", "Zed"]
    assert not pane.model.index(0, 5).data(MATCH_POSITIONS)


def test_scoped_hint_filter_only_matches_its_field_and_mixes_with_free_text(qtbot):
    pane = HintsPane()
    qtbot.addWidget(pane)
    pane.apply(
        p.Hints(
            [
                hint("Adam Smith", "Lantern"),
                hint("Adam Smith", "Map"),
                {**hint("Zoe", "Lantern"), "player_name": "Adam Smith"},
            ]
        )
    )
    pane.filter.setText('Finder:"adam smith" lant')
    assert [(r["finder_name"], r["item_name"]) for r in pane.model.rows] == [("Adam Smith", "Lantern")]
    assert pane.model.index(0, 0).data(MATCH_POSITIONS) == (0, 1, 2, 3, 5, 6, 7, 8, 9)
    assert not pane.model.index(0, 1).data(MATCH_POSITIONS)
    assert pane.model.index(0, 5).data(MATCH_POSITIONS) == (0, 1, 2, 3)
    for query in ("finder:zoe item:lant recipient:adam", 'from:zoe item:lant to:"adam smith"'):
        pane.filter.setText(query)
        assert [r["finder_name"] for r in pane.model.rows] == ["Zoe"]
    pane.filter.setText("finder:adam item:zzzzz")
    assert not pane.model.rows  # every scoped condition must match


def test_highlights_repaint_even_if_same_rows_match(qtbot):
    pane = HintsPane()
    qtbot.addWidget(pane)
    pane.show()
    pane.apply(p.Hints([hint(item="🗝 Cave Key")]))
    pane.filter.setText("item:cave")
    index = pane.model.index(0, 5)
    assert index.data(MATCH_POSITIONS) == (2, 3, 4, 5)
    with qtbot.waitSignal(pane.model.dataChanged):
        pane.filter.setText("item:key")
    assert index.data(MATCH_POSITIONS) == (7, 8, 9)
    assert not pane.view.viewport().grab().isNull()  # exercise painting, including the non-BMP character


def test_hint_logic_indicators_and_hiding_found(qtbot):
    pane = HintsPane()
    qtbot.addWidget(pane)
    rows = [
        ("In logic", False, "#AF99EF"),
        ("Glitched", False, "#C080DF"),
        ("Not in logic", False, None),
        ("Other world", False, None),
        ("Unknown", False, None),
        ("Found", True, "#00FF7F"),
    ]
    hints = [{**hint(finder=str(i)), "location": i, "logic": label, "found": found} for i, (label, found, _) in enumerate(rows)]
    pane.apply(p.Hints(hints))
    for i, (label, _, color) in enumerate(rows):
        idx = pane.model.index(i, 3)
        assert idx.data() == "" and idx.data(Qt.ItemDataRole.ToolTipRole) == label
        assert idx.data(Qt.ItemDataRole.AccessibleTextRole) == label
        assert idx.data(LOGIC_COLOR) == (QColor(color) if color else None)
    pane.hide_found.setChecked(True)
    assert [r["logic"] for r in pane.model.rows] == [label for label, found, _ in rows if not found]
    pane.hide_found.setChecked(False)
    assert len(pane.model.rows) == len(rows)


def test_filter_applies_to_rows_that_arrive_later(qtbot):
    pane = HintsPane()
    qtbot.addWidget(pane)
    pane.apply(p.Hints([hint("Bob", "Lantern")]))
    pane.filter.setText("zoe key")
    assert pane.model.rows == []
    pane.apply(p.Hints([hint("Bob", "Lantern"), hint("Zoe", "Key")]))
    assert [r["finder_name"] for r in pane.model.rows] == ["Zoe"]
    pane.filter.setText("")
    assert len(pane.model.rows) == 2


def test_sorting_does_not_rebuild_filter_text(monkeypatch):
    from multiverse_tracker.ui.models import RowsModel

    model = RowsModel([("a", "A"), ("b", "B")])
    model.set_filter("z")
    model.replace([{"a": 1, "b": "Z"}, {"a": 2, "b": "Z"}, {"a": 2, "b": "A"}])
    assert [r["a"] for r in model.rows] == [1, 2]
    built = []
    monkeypatch.setattr(model, "filter_text", lambda row: built.append(row) or "")
    model.sort(0, Qt.SortOrder.DescendingOrder)
    model.set_filter("zz")
    assert built == []
    assert [r["a"] for r in model.rows] == []


def test_sorting_and_moving_columns_do_not_refilter(monkeypatch):
    from multiverse_tracker import fuzzy
    from multiverse_tracker.ui.models import RowsModel

    model = RowsModel([("a", "A"), ("b", "B"), ("c", "C")])
    model.replace([{"a": 1, "b": "Zed", "c": "A"}, {"a": 1, "b": "Zoe", "c": "B"}, {"a": 2, "b": "Amy", "c": "C"}])
    model.set_filter("z")
    assert [r["b"] for r in model.rows] == ["Zed", "Zoe"]
    made = []
    real_matcher = fuzzy.Matcher
    monkeypatch.setattr(fuzzy, "Matcher", lambda query, **kwargs: made.append(query) or real_matcher(query, **kwargs))
    model.sort(2, Qt.SortOrder.DescendingOrder)
    assert [r["b"] for r in model.rows] == ["Zoe", "Zed"]
    model.set_tiebreak([2, 1, 0])
    model.sort(0)
    assert [r["b"] for r in model.rows] == ["Zed", "Zoe"]  # ties on a broken by c, ascending
    assert made == []
    model.set_filter("")
    assert [r["b"] for r in model.rows] == ["Zed", "Zoe", "Amy"]  # still sorted by a after unfiltering


def test_sort_order_does_not_depend_on_how_it_was_reached():
    # The filtered rows keep arrival order, so equal keys land the same whatever was sorted before.
    from multiverse_tracker.ui.models import RowsModel

    rows = [{"a": 1, "b": "Y"}, {"a": 1, "b": "X"}, {"a": 0, "b": "Z"}]
    direct = RowsModel([("a", "A"), ("b", "B")])
    direct.replace(rows)
    direct.set_tiebreak([0])  # no tiebreak column, so stability alone decides ties
    direct.sort(0)
    detour = RowsModel([("a", "A"), ("b", "B")])
    detour.replace(rows)
    detour.set_tiebreak([0])
    detour.sort(1)
    detour.sort(0)
    assert [r["b"] for r in direct.rows] == [r["b"] for r in detour.rows] == ["Z", "Y", "X"]


def test_checks_default_logic_sort_prioritizes_hinted_checks(qtbot):
    pane = ChecksPane()
    qtbot.addWidget(pane)
    pane.apply(
        p.SnapshotMsg(
            [
                {"id": n, "name": name, "group": group, "region": "R"}
                for n, (name, group) in enumerate([("A", "glitched"), ("B", "excluded"), ("C", "default"), ("Z", "hinted")])
            ],
            {},
            "no",
        )
    )
    header = pane.view.horizontalHeader()
    assert header.sortIndicatorSection() == 0
    assert header.sortIndicatorOrder() == Qt.SortOrder.AscendingOrder
    expected = [LocationGroup.hinted, LocationGroup.default, LocationGroup.glitched, LocationGroup.excluded]
    assert [r["group"] for r in pane.model.rows] == expected
    pane.filter.setText("Z")
    assert [r["name"] for r in pane.model.rows] == ["Z"]
    pane.filter.clear()
    pane.view.sortByColumn(0, Qt.SortOrder.DescendingOrder)
    assert [r["group"] for r in pane.model.rows] == expected[::-1]
    pane.view.sortByColumn(1, Qt.SortOrder.AscendingOrder)
    # All regions tie, so Logic uses the same ranks in ascending order.
    assert [r["group"] for r in pane.model.rows] == expected


def test_checks_hide_out_of_logic_and_excluded_independently(qtbot):
    pane = ChecksPane()
    qtbot.addWidget(pane)
    groups = [
        LocationGroup.hinted,
        LocationGroup.default,
        LocationGroup.hinted_glitched,
        LocationGroup.glitched,
        LocationGroup.out_of_logic,
        LocationGroup.excluded,
        LocationGroup.excluded_glitched,
        LocationGroup.excluded_out_of_logic,
        LocationGroup.unconnected,
    ]
    outside = {LocationGroup.out_of_logic, LocationGroup.excluded_out_of_logic}
    excluded = {LocationGroup.excluded, LocationGroup.excluded_glitched, LocationGroup.excluded_out_of_logic}
    rows = {group: {"id": i, "name": str(i), "region": "R", "group": group.name} for i, group in enumerate(reversed(groups))}
    pane.apply(
        p.SnapshotMsg(
            [row for group, row in rows.items() if group not in outside],
            {},
            "no",
            out_of_logic=[row for group, row in rows.items() if group in outside],
        )
    )
    assert [r["group"] for r in pane.model.rows] == [group for group in groups if group not in outside]
    pane.hide_out_of_logic.setChecked(False)
    assert [r["group"] for r in pane.model.rows] == groups
    colors = ["#AF99EF", "#dddddd", "#C080DF", "#6495ED", None, "#999999", "#8f8fb5", None, "#FF7700"]
    for i, color in enumerate(colors):
        idx = pane.model.index(i, 0)
        assert idx.data() == ""
        assert idx.data(LOGIC_COLOR) == (QColor(color) if color else None)
    assert pane.model.index(4, 0).data(Qt.ItemDataRole.ToolTipRole) == "Not in logic"
    pane.hide_excluded.setChecked(True)
    assert [r["group"] for r in pane.model.rows] == [group for group in groups if group not in excluded]
    pane.hide_out_of_logic.setChecked(True)
    assert [r["group"] for r in pane.model.rows] == [group for group in groups if group not in outside | excluded]


def test_console_plaintext_colors_cap_and_position(qtbot):
    pane = ConsolePane()
    qtbot.addWidget(pane)
    pane.show()
    pane.append(p.Printed([{"text": "<b>x</b>", "color": "plum"}], "chat"))
    assert "<b>x</b>" in pane.view.toPlainText()
    for i in range(100):
        pane.append(p.Printed([{"text": f"Line {i}"}], "chat"))
    pane.view.verticalScrollBar().setValue(0)
    pane.append(p.Printed([{"text": "end"}], "chat"))
    assert pane.view.verticalScrollBar().value() == 0
    pane.view.document().setMaximumBlockCount(10)
    pane.append(p.Printed([{"text": "\n" * 20}], "chat"))
    assert pane.view.document().blockCount() <= 10


def test_status_counts_and_logic_availability(qtbot):
    strip = StatusStrip()
    qtbot.addWidget(strip)
    msg = snapshot(2)
    msg.counts.update(excluded=4, ignored=2)
    strip.apply(msg)
    assert "Checks 1/501   In logic" in strip.text()
    assert "unvalidated" not in strip.text() and "Logic unavailable" not in strip.text()
    assert "Skipped 6" in strip.text() and "4 excluded, 2 ignored" in strip.toolTip()
    strip.apply(p.SnapshotMsg([], {"checked": 1, "total": 501}, "no", logic_available=False))
    assert strip.text() == "Checks 1/501   Logic unavailable"
    assert not strip.toolTip()
    strip.apply(msg)
    strip.clear()
    assert not strip.toolTip()


def test_explain_sends_the_real_location_name_not_the_alias(qtbot):
    pane = ChecksPane()
    qtbot.addWidget(pane)
    pane.apply(
        p.SnapshotMsg(
            [
                {
                    "id": 1,
                    "name": "Free 1 (The Fridge)",
                    "base_name": "Free 1",
                    "region": "R",
                    "group": "default",
                }
            ],
            {},
            "no",
        )
    )
    pane.view.selectRow(0)
    with qtbot.waitSignal(pane.explain_requested) as signal:
        pane.explain_selected()
    assert signal.args == ["Free 1"]
