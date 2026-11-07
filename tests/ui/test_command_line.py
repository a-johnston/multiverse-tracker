import pytest
from PySide6.QtCore import Qt

from multiverse_tracker.session.protocol import Names
from multiverse_tracker.ui.command_line import CommandLine, completion_context


@pytest.mark.parametrize(
    "text,kind,query",
    [
        ("!hint greg", "item", "greg"),
        ("!hint_location big ch", "location", "big ch"),
        ("!hi", "command", "!hi"),
        ("/ign", "command", "/ign"),
        ("hello there", "none", ""),
    ],
)
def test_context(text, kind, query):
    assert completion_context(text)[:2] == (kind, query)


def test_fuzzy_enter_escape_and_history(qtbot):
    line = CommandLine()
    qtbot.addWidget(line)
    line.show()
    line.set_names(
        Names(
            ["Greg the Green Rupee", "Golden Scale"],
            [],
            ["Free 1"],
            ["!hint", "/ignore"],
        )
    )
    qtbot.keyClicks(line, "!hint greg")
    assert line.popup_items()[0] == "Greg the Green Rupee"
    assert line.popup.model().data(
        line.popup.model().index(0, 0), Qt.ItemDataRole.UserRole
    )
    with qtbot.waitSignal(line.submitted) as signal:
        qtbot.keyClick(line, Qt.Key.Key_Return)
    assert signal.args == ["!hint Greg the Green Rupee"]
    qtbot.keyClick(line, Qt.Key.Key_Up)
    assert line.text() == "!hint Greg the Green Rupee"
    line.setText("!hint greg")
    line.refresh()
    qtbot.keyClick(line, Qt.Key.Key_Escape)
    assert not line.popup.isVisible() and line.text() == "!hint greg"
    line.setText("hello")
    line.refresh()
    with qtbot.waitSignal(line.submitted) as signal:
        qtbot.keyClick(line, Qt.Key.Key_Return)
    assert signal.args == ["hello"]


def test_credentials_not_kept_in_history(qtbot):
    line = CommandLine()
    qtbot.addWidget(line)
    line.setText("!admin login secret")
    qtbot.keyClick(line, Qt.Key.Key_Return)
    assert not line.history


def test_trailing_space_with_no_query_does_not_pick_an_item(qtbot):
    # Picking the alphabetically first item here would spend hint points on it.
    line = CommandLine()
    qtbot.addWidget(line)
    line.show()
    line.set_names(Names(["Alpha", "Lamp"], [], [], ["!hint"]))
    qtbot.keyClicks(line, "!hint ")
    assert line.popup_items() == ["Alpha", "Lamp"]
    with qtbot.waitSignal(line.submitted) as signal:
        qtbot.keyClick(line, Qt.Key.Key_Return)
    assert signal.args == ["!hint "]


def test_arrow_key_selects_from_an_empty_query(qtbot):
    line = CommandLine()
    qtbot.addWidget(line)
    line.show()
    line.set_names(Names(["Alpha", "Lamp"], [], [], ["!hint"]))
    qtbot.keyClicks(line, "!hint ")
    qtbot.keyClick(line, Qt.Key.Key_Down)
    with qtbot.waitSignal(line.submitted) as signal:
        qtbot.keyClick(line, Qt.Key.Key_Return)
    assert signal.args == ["!hint Alpha"]
