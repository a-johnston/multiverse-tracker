import json
import time
from datetime import UTC, datetime

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QContextMenuEvent
from PySide6.QtWidgets import QApplication, QMenu, QPushButton, QStyleOptionHeader
from test_shell import Host

from multiverse_tracker.fuzzy import SearchOptions
from multiverse_tracker.session import protocol as p
from multiverse_tracker.ui.main_window import MainWindow
from multiverse_tracker.ui.models import MATCH_POSITIONS
from multiverse_tracker.ui.players_pane import PlayersPane
from multiverse_tracker.ui.slot_data_dialog import SlotDataDialog


def row(name="Bob", state="BK", age=0, **extra):
    return {
        "slot": 2,
        "name": name,
        "game": "Game",
        "state": state,
        "in_logic": 0,
        "glitched": 1,
        "checked": 3,
        "total": 11,
        "last_check": time.time() - age * 60,
        "yaml": "/bob.yaml",
        "options": "mode: normal",
        "assigned": name,
        "can_hint": state in {"BK", "Going", "Goal"},
        **extra,
    }


def test_sort_and_dim(qtbot):
    pane = PlayersPane()
    qtbot.addWidget(pane)
    pane.apply(p.Players([row("Going", "Going", 1), row("BK10", age=10), row("Goal", "Goal"), row("BK40", age=40)]))
    assert [r["name"] for r in pane.model.rows] == ["BK40", "BK10", "Going", "Goal"]
    assert pane.model.data(pane.model.index(3, 0), Qt.ItemDataRole.ForegroundRole) == QColor("#999999")
    assert pane.model.data(pane.model.index(1, 7)) == "10 min ago"
    assert pane.model.data(pane.model.index(0, 6)) == "3 / 11"
    with qtbot.waitSignal(pane.model.dataChanged) as signal:
        pane.timer.timeout.emit()
    assert [idx.column() for idx in signal.args[:2]] == [7, 7]


def test_tooltips_show_full_cell_values_and_copy_keeps_all_options(qtbot, monkeypatch):
    pane = PlayersPane()
    qtbot.addWidget(pane)
    instant = datetime(2026, 1, 4, 5, 6, 7, tzinfo=UTC)
    monkeypatch.setattr(time, "time", lambda: instant.timestamp() + 3600)
    options = "\n".join(f"option_{i}: value" for i in range(150))
    player = row(
        game="A long game name", checked=175, total=912, last_check=instant.timestamp(), options=options, excluded=4, ignored=2
    )
    pane.apply(p.Players([player]))
    model = pane.model
    tips = [model.index(0, col).data(Qt.ItemDataRole.ToolTipRole) for col in range(model.columnCount())]
    assert tips == [
        "Bob",
        "A long game name",
        "BK",
        "0",
        "1",
        "6 unchecked (4 excluded, 2 ignored)",
        "175/912 (19.2%)",
        f"1 h ago ({instant.astimezone():%Y-%m-%d %H:%M:%S %Z})",
        None,
    ]
    pane.assignment_menu(player).actions()[-1].trigger()
    assert QApplication.clipboard().text() == f"A long game name · BK\nBob · YAML: /bob.yaml\n{options}"


def test_unknown_progress_and_zero_total_tooltips_use_display_value(qtbot):
    pane = PlayersPane()
    qtbot.addWidget(pane)
    pane.apply(p.Players([row("Unknown", checked=None, total=None, last_check=None), row("Empty", checked=0, total=0)]))
    model = pane.model
    assert model.index(0, 5).data() == "–"
    assert model.index(0, 6).data(Qt.ItemDataRole.ToolTipRole) == "– / –"
    assert model.index(0, 7).data(Qt.ItemDataRole.ToolTipRole) == "–"
    assert model.index(1, 6).data(Qt.ItemDataRole.ToolTipRole) == "0 / 0"


def test_hint_buttons_follow_admin(qtbot):
    pane = PlayersPane()
    qtbot.addWidget(pane)
    pane.show()
    pane.apply(p.Players([row()], ["Bob"]))

    hint_column = pane.model.columnCount() - 1
    assert pane.view.isColumnHidden(hint_column)
    assert pane.view.indexWidget(pane.model.index(0, hint_column)) is None
    pane.apply(p.AdminState(True))
    assert not pane.view.isColumnHidden(hint_column)

    def button():
        widget = pane.view.indexWidget(pane.model.index(0, hint_column))
        assert isinstance(widget, QPushButton)
        return widget

    assert button().isVisible()
    with qtbot.waitSignal(pane.hint_requested) as signal:
        button().click()
    assert signal.args == ["Bob"]
    pane.apply(p.AdminState(False))
    assert pane.view.isColumnHidden(hint_column)
    pane.apply(p.AdminState(True))
    qtbot.waitUntil(button().isVisible)


def test_players_columns_have_padding_and_keep_custom_widths(qtbot):
    pane = PlayersPane()
    qtbot.addWidget(pane)
    pane.resize(750, 300)
    pane.show()
    pane.apply(p.Players([row(game="A long game name")]))
    pane.apply(p.AdminState(True))
    hint_column = pane.model.columnCount() - 1
    button = pane.view.indexWidget(pane.model.index(0, hint_column))
    assert isinstance(button, QPushButton)
    view = pane.view
    header = view.horizontalHeader()
    qtbot.waitUntil(
        lambda: view.columnWidth(hint_column) >= button.sizeHint().width() and header.length() == view.viewport().width()
    )
    metrics = header.fontMetrics()
    for index, label in enumerate(("In logic", "Glitched", "Skipped", "Checked", "Last check"), 3):
        assert pane.model.headerData(header.logicalIndex(index), Qt.Orientation.Horizontal) == label
        assert view.columnWidth(index) > metrics.horizontalAdvance(label)
    for index in (0, 1):
        view.setColumnWidth(index, view.columnWidth(index) + 20)
    columns = range(pane.model.columnCount())
    widths = [view.columnWidth(i) for i in columns]
    pane.resize(1000, 300)
    pane.apply(p.Players([row(game="A different game")]))
    assert [view.columnWidth(i) for i in columns] == widths
    view.horizontalHeader().customContextMenuRequested.emit(QPoint())
    assert sum(view.columnWidth(i) for i in columns) == view.viewport().width()
    assert view.columnWidth(hint_column) == widths[hint_column]
    pane.apply(p.AdminState(False))
    assert view.isColumnHidden(hint_column) and sum(view.columnWidth(i) for i in columns) == view.viewport().width()


def test_players_headers_shorten_when_resized_or_fit_to_a_narrow_pane(qtbot):
    pane = PlayersPane()
    qtbot.addWidget(pane)
    pane.resize(900, 300)
    pane.show()
    view = pane.view
    header = view.horizontalHeader()
    columns = range(3, 6)
    full = ("In logic", "Glitched", "Skipped")
    short = ("L", "G", "S")

    def labels():
        options = [QStyleOptionHeader() for _ in columns]
        for option, column in zip(options, columns, strict=True):
            header.initStyleOption(option)
            header.initStyleOptionForIndex(option, column)
        return tuple(option.text for option in options)

    def fit():
        header.customContextMenuRequested.emit(QPoint())

    qtbot.waitUntil(lambda: header.length() == view.viewport().width())
    assert labels() == full
    for column in columns:
        view.setColumnWidth(column, header.minimumSectionSize())
    assert labels() == short
    assert tuple(pane.model.headerData(i, Qt.Orientation.Horizontal, Qt.ItemDataRole.ToolTipRole) for i in columns) == full

    pane.resize(400, 300)
    fit()
    assert header.length() == view.viewport().width()
    assert labels() == short

    pane.resize(900, 300)
    fit()
    assert header.length() == view.viewport().width()
    assert labels() == full


def test_assign_menu_emits(qtbot):
    pane = PlayersPane()
    qtbot.addWidget(pane)
    unmatched = row(state="No YAML", checked=None, total=None, in_logic=None, glitched=None, yaml="")
    pane.apply(p.Players([unmatched], ["Alice (old.yaml)", "Alice (current.yaml)"]))
    assert pane.model.index(0, 6).data() == "– / –"
    menu = pane.assignment_menu(pane.model.rows[0])
    submenu = menu.actions()[0].menu()
    assert isinstance(submenu, QMenu)
    assert [a.text() for a in submenu.actions()] == ["Alice (old.yaml)", "Alice (current.yaml)"]
    with qtbot.waitSignal(pane.assign_requested) as signal:
        submenu.actions()[0].trigger()
    assert signal.args == ["Bob", "Alice (old.yaml)"]


def test_slot_data_dialog_preview_reset_and_disconnect(qtbot, tmp_path):
    host = Host()
    window = MainWindow(host, tmp_path / "s.json")
    qtbot.addWidget(window)
    pane = window.players
    player = row(state="No YAML", can_hint=False)
    pane.apply(p.Players([player]))
    menu = pane.assignment_menu(player)
    next(action for action in menu.actions() if action.text() == "Slot data…").trigger()
    (dialog,) = pane.findChildren(SlotDataDialog)
    request = host.sent[-1]
    assert isinstance(request, p.RequestSlotData) and request.slot == 2
    assert not dialog.preview.isEnabled()
    host.message.emit(p.SlotData(request.request, {"no_logic": 1, "tricks": ["one"]}))
    assert dialog.table.rowCount() == 2
    server_value = dialog.table.item(0, 1)
    assert server_value is not None and server_value.text() == "1" and not (server_value.flags() & Qt.ItemFlag.ItemIsEditable)
    tricks = dialog.table.item(1, 1)
    assert tricks is not None and tricks.toolTip() == '["one"]'

    override = dialog.table.item(0, 2)
    assert override is not None
    override.setText("not JSON")
    dialog.preview.click()
    assert host.sent[-1] == request and "valid JSON" in dialog.preview_status.text()
    override.setText("0")
    dialog.preview.click()
    preview = host.sent[-1]
    assert isinstance(preview, p.PreviewSlotData) and preview.overrides == {"no_logic": 0}
    note = "Some worlds may ignore these overrides."
    host.message.emit(p.SlotDataPreview(preview.request, {"in_logic": 37, "glitched": 5, "excluded": 1}, note))
    assert "Simulated — In logic: 37" in dialog.preview_status.text()
    assert note in dialog.preview_status.text()
    assert pane.model.rows == [player]
    dialog.reset.click()
    assert not override.text() and not dialog.preview_status.text() and server_value.text() == "1"
    host.message.emit(p.Status("disconnected", "Disconnected"))
    assert not dialog.isVisible()


def test_slot_data_fuzzy_field_search_ranks_matches_without_losing_edits(qtbot):
    pane = PlayersPane()
    qtbot.addWidget(pane)
    with qtbot.waitSignal(pane.slot_data_command) as loaded:
        menu = pane.assignment_menu(row())
        next(action for action in menu.actions() if action.text() == "Slot data…").trigger()
    (dialog,) = pane.findChildren(SlotDataDialog)
    (request,) = loaded.args
    values = {"no_logic": 1, "a_big_goron": 0, "big_goron": 0, "bg_goron": 0}
    pane.apply_slot_data(p.SlotData(request.request, values))

    def visible_names():
        return [dialog._cell(i, 0).text() for i in range(dialog.table.rowCount()) if not dialog.table.isRowHidden(i)]

    assert visible_names() == sorted(values)
    dialog._cell(3, 2).setText("0")  # Edit no_logic before it becomes hidden.
    dialog.filter.setText("big goron")
    assert visible_names() == ["big_goron", "a_big_goron", "bg_goron"]
    assert tuple(dialog._cell(0, 0).data(MATCH_POSITIONS)) == (0, 1, 2, 4, 5, 6, 7, 8)
    dialog._cell(0, 2).setText("true")
    pane.set_search_options(SearchOptions(fuzzy=False))
    assert visible_names() == ["big_goron", "a_big_goron"]
    dialog.filter.clear()
    assert visible_names() == sorted(values)
    assert dialog._cell(2, 2).text() == "true"
    dialog.filter.setText("big goron")
    with qtbot.waitSignal(pane.slot_data_command) as preview:
        dialog.preview.click()
    assert preview.args[0].overrides == {"big_goron": True, "no_logic": 0}


def test_slot_data_context_menu_copies_original_json(qtbot):
    pane = PlayersPane()
    qtbot.addWidget(pane)
    dialog = SlotDataDialog(pane, 2, "Bob", lambda: 1)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.load()
    tricks = ['A long trick name with "quotes"', "Another trick in Déku Tree"] * 10
    dialog.apply(p.SlotData(1, {"no_logic": 1, "tricks_in_logic": tricks}))
    dialog.filter.setText("tricks in logic")
    override = dialog.table.item(0, 2)
    assert override is not None
    override.setText("[]")
    dialog.table.setColumnWidth(1, 55)
    point = dialog.table.visualRect(dialog.table.model().index(0, 0)).center()
    viewport = dialog.table.viewport()
    event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, point, viewport.mapToGlobal(point))
    QApplication.sendEvent(viewport, event)
    menu = dialog.table.findChild(QMenu)
    assert menu is not None and menu.isVisible()
    (action,) = menu.actions()
    assert action.text() == "Copy server value"
    action.trigger()
    menu.hide()
    assert QApplication.clipboard().text() == json.dumps(tricks, ensure_ascii=False)
    assert override.text() == "[]"


def test_players_pane_contains_only_the_table(qtbot):
    pane = PlayersPane()
    qtbot.addWidget(pane)
    layout = pane.layout()
    assert layout is not None and layout.count() == 1
    item = layout.itemAt(0)
    assert item is not None and item.widget() is pane.view


def test_error_row_shows_reason_and_no_hint_button(qtbot):
    pane = PlayersPane()
    qtbot.addWidget(pane)
    pane.apply(p.AdminState(True))
    failed = row("Carol", "Error", in_logic=None, glitched=None, yaml="", options="Couldn't load this world: not installed")
    pane.apply(p.Players([failed, row("Bob", "Going", 1)]))
    assert [r["name"] for r in pane.model.rows] == ["Bob", "Carol"]  # Errors sort last.
    model = pane.model
    assert model.index(1, 3).data() == "–" and model.index(1, 4).data() == "–"
    assert model.index(1, 0).data(Qt.ItemDataRole.ToolTipRole) == "Carol"
    assert model.index(1, 0).data(Qt.ItemDataRole.ForegroundRole) == QColor("#EE0000")
    pane.assignment_menu(failed).actions()[-1].trigger()
    assert "Couldn't load this world: not installed" in QApplication.clipboard().text()
    hint_column = model.columnCount() - 1
    assert pane.view.indexWidget(model.index(0, hint_column)) is not None
    assert pane.view.indexWidget(model.index(1, hint_column)) is None
    pane.apply(p.Players([failed]))
    assert pane.view.isColumnHidden(hint_column)


def test_closing_players_tab_turns_the_feature_off(qtbot, tmp_path):
    host = Host()
    window = MainWindow(host, tmp_path / "s.json")
    qtbot.addWidget(window)
    window.show()
    window.docks["Checks"].raise_()  # Tabbing away from Players doesn't count as closing it.
    assert window.players_enabled()
    assert not any(isinstance(m, p.SetPlayersEnabled) for m in host.sent), host.sent
    window.docks["Players"].toggleViewAction().trigger()
    assert host.sent[-1] == p.SetPlayersEnabled(False) and not window.players_enabled()
    window.bar.address.setText("localhost:1")
    window.bar.name.setText("Alice")
    window.bar.connect_clicked()
    assert host.sent[-2:] == [p.SetPlayersEnabled(False), p.Connect("localhost:1", "Alice", "")]
    window.docks["Players"].toggleViewAction().trigger()
    assert host.sent[-1] == p.SetPlayersEnabled(True)
