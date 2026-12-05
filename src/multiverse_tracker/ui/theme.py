"""Applies an Appearance to the running app, and holds the resolved colors that tables and the console draw with."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPalette

from multiverse_tracker.theme import Appearance, resolve

# Resolved colors by name, replaced in place on every apply. Views read them as they paint.
COLORS: dict[str, QColor] = {name: QColor(value) for name, value in resolve("dark").items()}

_SCHEMES = {"dark": Qt.ColorScheme.Dark, "light": Qt.ColorScheme.Light}
_default_font: QFont | None = None


def color(name: str | None) -> QColor | None:
    """A theme color by name (a status or an Archipelago console color); None for no name."""
    return QColor(COLORS[name]) if name in COLORS else None


def system_base() -> str:
    """The system's light or dark preference; Dark when the platform doesn't say."""
    return "light" if QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Light else "dark"


def apply(app: QGuiApplication, appearance: Appearance) -> str:
    """Restyle the whole app. Returns the base used: Dark or Light."""
    global _default_font
    hints = app.styleHints()
    if appearance.theme in _SCHEMES:
        hints.setColorScheme(_SCHEMES[appearance.theme])  # So native window frames match where the platform allows.
    else:
        hints.unsetColorScheme()
    base = appearance.base(system_base())
    colors = resolve(base, appearance.colors.get(base))
    COLORS.clear()
    COLORS.update((name, QColor(value)) for name, value in colors.items())
    app.setPalette(_palette(colors))

    if _default_font is None:
        _default_font = QFont(app.font())
    font = QFont(_default_font)
    if appearance.font_family:
        font.setFamily(appearance.font_family)
    if appearance.font_size:
        font.setPointSize(appearance.font_size)
    app.setFont(font)
    return base


def default_font_size() -> int:
    return (_default_font or QGuiApplication.font()).pointSize()


def _palette(colors: dict[str, str]) -> QPalette:
    palette = QPalette()
    role = QPalette.ColorRole
    for roles, name in [
        ((role.Window, role.Button, role.ToolTipBase), "background"),
        ((role.Base,), "panel"),
        ((role.AlternateBase,), "alternate"),
        ((role.WindowText, role.Text, role.ButtonText, role.ToolTipText), "text"),
        ((role.PlaceholderText,), "placeholder"),
        ((role.Highlight,), "accent"),
        ((role.HighlightedText,), "selected_text"),
        ((role.Link,), "link"),
    ]:
        for item in roles:
            palette.setColor(item, QColor(colors[name]))
    palette.setColor(role.BrightText, QColor("#ffffff"))
    for item in (role.WindowText, role.Text, role.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, item, QColor(colors["disabled"]))
    return palette
