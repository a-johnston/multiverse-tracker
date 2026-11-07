from dataclasses import replace

from PySide6.QtCore import Qt

from multiverse_tracker.session import protocol as p
from multiverse_tracker.ui.checks_pane import ChecksPane
from multiverse_tracker.ui.console_pane import ConsolePane
from multiverse_tracker.ui.hints_pane import HintsPane
from multiverse_tracker.ui.status_strip import StatusStrip


def snapshot(n=500):
    return p.SnapshotMsg(
        [
            {"id": i, "name": f"Location {i}", "region": "Region", "group": "default"}
            for i in range(n)
        ],
        {"checked": 1, "total": 501, "in_logic": n},
        "no",
        None,
    )


def test_refresh_keeps_scroll_selection_and_groups(qtbot):
    pane = ChecksPane()
    qtbot.addWidget(pane)
    pane.resize(500, 300)
    pane.show()
    pane.apply(snapshot())
    pane.view.selectRow(250)
    pane.view.verticalScrollBar().setValue(200)
    pane.apply(snapshot(499))
    assert pane.view.verticalScrollBar().value() == 200
    assert pane.model.rows[pane.view.currentIndex().row()]["id"] == 250
    msg = snapshot(0)
    msg.entries.extend(
        [
            {"id": 1, "name": "Z", "region": "R", "group": "glitched"},
            {"id": 2, "name": "A", "region": "R", "group": "hinted"},
        ]
    )
    pane.apply(msg)
    assert pane.model.rows[0]["group"] == "hinted"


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


def test_hint_edit_emits_real_ids(qtbot):
    pane = HintsPane()
    qtbot.addWidget(pane)
    pane.apply(
        p.Hints(
            [
                {
                    "location": 123,
                    "finding_player": 2,
                    "item_name": "Lamp",
                    "location_name": "Tower",
                    "player_name": "Alice",
                    "finder_name": "Bob",
                    "found": False,
                    "logic": "In logic",
                    "status": 0,
                }
            ]
        )
    )
    with qtbot.waitSignal(pane.status_changed) as signal:
        pane.model.setData(pane.model.index(0, 5), 30, Qt.ItemDataRole.EditRole)
    assert signal.args == [2, 123, 30]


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


def test_status_counts_and_bot(qtbot):
    strip = StatusStrip()
    qtbot.addWidget(strip)
    msg = replace(
        snapshot(2), bk_status={"state": "cooldown", "hints_used": 1, "cap": 10}
    )
    strip.apply(msg)
    assert (
        "1/501" in strip.text()
        and "cooldown" in strip.text()
        and "1/10" in strip.text()
    )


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
            None,
        )
    )
    pane.view.selectRow(0)
    with qtbot.waitSignal(pane.explain_requested) as signal:
        pane.explain_selected()
    assert signal.args == ["Free 1"]
