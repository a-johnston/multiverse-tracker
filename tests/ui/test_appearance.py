import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette, QTextCursor
from PySide6.QtWidgets import QApplication, QColorDialog
from test_panes import snapshot
from test_shell import Host

from multiverse_tracker import theme
from multiverse_tracker.session import protocol as p
from multiverse_tracker.settings import load
from multiverse_tracker.theme import Appearance
from multiverse_tracker.ui import theme as ui_theme
from multiverse_tracker.ui.main_window import MainWindow
from multiverse_tracker.ui.models import LOGIC_COLOR
from multiverse_tracker.ui.settings_dialog import SettingsDialog

DERIVED = {"alternate", "placeholder", "disabled", "selected_text"}


@pytest.mark.parametrize("base", theme.BASES)
def test_every_theme_color_is_readable(qapp, base):
    ui_theme.apply(qapp, Appearance(base))
    palette = qapp.palette()
    panel = palette.color(QPalette.ColorRole.Base).name()
    assert theme.contrast(palette.color(QPalette.ColorRole.Text).name(), panel) >= 4.5
    selection = palette.color(QPalette.ColorRole.Highlight).name()
    assert theme.contrast(palette.color(QPalette.ColorRole.HighlightedText).name(), selection) >= 4.5
    for name, color in ui_theme.COLORS.items():
        if name not in theme.INTERFACE_COLORS and name not in DERIVED:
            assert theme.contrast(color.name(), panel) >= 3, name


def first_fragment_color(window):
    cursor = QTextCursor(window.console.view.document())
    cursor.movePosition(QTextCursor.MoveOperation.Right)
    return cursor.charFormat().foreground().color()


def test_theme_menu_switches_and_recolors_everything(qtbot, tmp_path):
    window = MainWindow(Host(), tmp_path / "s.json")
    qtbot.addWidget(window)
    checks = snapshot(1)
    checks.entries[0]["group"] = "hinted"
    window.checks.apply(checks)
    window.console.append(p.Printed([{"text": "Lamp", "color": "plum"}, {"text": " plain"}], "tracker"))
    hinted = window.checks.model.index(0, 0)
    assert window.theme_actions["system"].isChecked()  # The default; offscreen has no preference, so Dark.
    assert hinted.data(LOGIC_COLOR) == QColor(theme.base_colors("dark")["hinted"])

    window.theme_actions["light"].trigger()
    light = theme.resolve("light")
    assert window.theme_actions["light"].isChecked() and load(window.settings_path).theme == "light"
    assert QApplication.palette().color(QPalette.ColorRole.Base) == QColor(light["panel"])
    assert hinted.data(LOGIC_COLOR) == QColor(light["hinted"])
    assert window.console.view.toPlainText() == "Lamp plain"
    assert first_fragment_color(window) == QColor(light["plum"])


def test_matching_the_system_follows_its_changes(qtbot, tmp_path, monkeypatch):
    system = "dark"
    monkeypatch.setattr(ui_theme, "system_base", lambda: system)
    window = MainWindow(Host(), tmp_path / "s.json")
    qtbot.addWidget(window)
    panel = lambda: QApplication.palette().color(QPalette.ColorRole.Base)
    assert panel() == QColor(theme.resolve("dark")["panel"])
    system = "light"
    QApplication.styleHints().colorSchemeChanged.emit(Qt.ColorScheme.Light)
    assert panel() == QColor(theme.resolve("light")["panel"])
    window.set_theme("dark")
    QApplication.styleHints().colorSchemeChanged.emit(Qt.ColorScheme.Light)
    assert panel() == QColor(theme.resolve("dark")["panel"])  # A chosen theme ignores the system.


def test_customizing_previews_and_cancel_restores(qtbot, tmp_path, monkeypatch):
    window = MainWindow(Host(), tmp_path / "s.json")
    qtbot.addWidget(window)
    window.set_theme("dark")
    monkeypatch.setattr(QColorDialog, "getColor", lambda *_: QColor("#123456"))

    def customize(dialog):
        assert dialog.tabs.currentIndex() == 1  # Opened from View > Theme > Customize.
        assert dialog.colors_group.title() == "Dark theme colors"
        dialog.color_buttons["hinted"].click()
        assert ui_theme.COLORS["hinted"] == QColor("#123456")  # Previewed in the window.
        assert dialog.reset_buttons["hinted"].isEnabled() and dialog.color_buttons["hinted"].text() == "#123456"
        dialog.theme.setCurrentIndex(dialog.theme.findData("light"))
        assert dialog.colors_group.title() == "Light theme colors"
        assert not dialog.reset_buttons["hinted"].isEnabled()  # Each theme keeps its own changes.
        return 0

    monkeypatch.setattr(SettingsDialog, "exec", customize)
    assert not window.configure(appearance=True)
    assert ui_theme.COLORS["hinted"] == QColor(theme.base_colors("dark")["hinted"])
    assert window.theme_actions["dark"].isChecked() and load(window.settings_path).theme_colors == {}


def test_customized_colors_are_saved_per_theme_and_can_be_reset(qtbot, tmp_path, monkeypatch):
    window = MainWindow(Host(), tmp_path / "s.json")
    qtbot.addWidget(window)
    window.set_theme("light")
    monkeypatch.setattr(QColorDialog, "getColor", lambda *_: QColor("#123456"))
    monkeypatch.setattr(SettingsDialog, "exec", lambda dialog: dialog.color_buttons["text"].click() or 1)
    monkeypatch.setattr(SettingsDialog, "accept", lambda dialog: None)
    assert window.configure()
    saved = load(window.settings_path)
    assert saved.theme_colors == {"light": {"text": "#123456"}}
    assert ui_theme.COLORS["in_logic"] == QColor("#123456")  # In logic follows the text color unless changed.
    window.set_theme("dark")
    assert QApplication.palette().color(QPalette.ColorRole.Text) == QColor(theme.base_colors("dark")["text"])

    def reset(dialog):
        dialog.theme.setCurrentIndex(dialog.theme.findData("light"))
        assert dialog.reset_colors.isEnabled()
        dialog.reset_colors.click()
        return 1

    monkeypatch.setattr(SettingsDialog, "exec", reset)
    assert window.configure()
    assert load(window.settings_path).theme_colors == {} and load(window.settings_path).theme == "light"


def test_font_settings_resize_text_and_rows(qtbot, tmp_path, monkeypatch):
    window = MainWindow(Host(), tmp_path / "s.json")
    qtbot.addWidget(window)
    window.show()  # Qt resolves fonts for hidden widgets only once they're shown.
    rows = window.checks.view.verticalHeader()
    before = rows.defaultSectionSize()

    def bigger(dialog):
        dialog.font_size.setCurrentIndex(dialog.font_size.findData(24))
        return 1

    monkeypatch.setattr(SettingsDialog, "exec", bigger)
    monkeypatch.setattr(SettingsDialog, "accept", lambda dialog: None)
    assert window.configure()
    assert QApplication.font().pointSize() == 24 and load(window.settings_path).font_size == 24
    qtbot.waitUntil(lambda: rows.defaultSectionSize() > before)  # Qt posts font changes to widgets.
    again = MainWindow(Host(), window.settings_path)
    qtbot.addWidget(again)
    assert QApplication.font().pointSize() == 24
