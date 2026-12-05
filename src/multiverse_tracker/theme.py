"""Theme data: the built-in Dark and Light bases, which of their colors can be changed, and how a choice resolves.

Pure Python; `ui/theme.py` applies the result to Qt.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field

MODES = {"system": "Match system", "dark": "Dark", "light": "Light"}
BASES = ("dark", "light")
FONT_SIZES = (8, 9, 10, 11, 12, 13, 14, 15, 16, 18, 20, 22, 24)  # 0 means the platform's default size
MIN_FONT_SIZE, MAX_FONT_SIZE = 6, 48

# Colors Settings lets you change, in the order it shows them. Each base keeps its own changes, so switching
# between Dark and Light never leaves one base's colors on the other's background.
INTERFACE_COLORS = {"background": "Background", "panel": "Tables and fields", "text": "Text", "accent": "Selection"}
STATUS_COLORS = {
    "in_logic": "In logic",
    "hinted": "Hinted",
    "glitched": "Glitched",
    "hinted_glitched": "Hinted + glitched",
    "excluded": "Excluded",
    "excluded_glitched": "Excluded + glitched",
    "unconnected": "Unconnected entrance",
    "found": "Found",
    "error": "Error",
    "goal": "Goal reached",
    "match": "Search match",
}
EDITABLE = INTERFACE_COLORS | STATUS_COLORS

# "in_logic" is left out so that by default it follows the text color. The rest after "match" are the
# names Archipelago colors console text with, tuned to stay readable on each base.
_BASE_COLORS = {
    "dark": {
        "background": "#2b2b2b",
        "panel": "#1e1e1e",
        "text": "#dddddd",
        "accent": "#3d6ea5",
        "hinted": "#af99ef",
        "glitched": "#6495ed",
        "hinted_glitched": "#c080df",
        "excluded": "#999999",
        "excluded_glitched": "#8f8fb5",
        "unconnected": "#ff7700",
        "found": "#00ff7f",
        "error": "#ee0000",
        "goal": "#999999",
        "match": "#fafad2",
        "link": "#6495ed",
        "plum": "#af99ef",
        "red": "#ee0000",
        "green": "#00ff7f",
        "yellow": "#fafad2",
        "blue": "#6495ed",
        "cyan": "#00eeee",
        "magenta": "#ee00ee",
        "white": "#ffffff",
        "orange": "#ff7700",
        "slateblue": "#6d8be8",
        "salmon": "#fa8072",
    },
    "light": {
        "background": "#efefef",
        "panel": "#ffffff",
        "text": "#1f1f1f",
        "accent": "#2f65a8",
        "hinted": "#7346c9",
        "glitched": "#1f5fc2",
        "hinted_glitched": "#9433b8",
        "excluded": "#6e6e6e",
        "excluded_glitched": "#5a5a96",
        "unconnected": "#b04a00",
        "found": "#11793a",
        "error": "#c01818",
        "goal": "#7a7a7a",
        "match": "#a87b00",
        "link": "#1f5fc2",
        "plum": "#7346c9",
        "red": "#c01818",
        "green": "#11793a",
        "yellow": "#856600",
        "blue": "#1f5fc2",
        "cyan": "#00777f",
        "magenta": "#a3168f",
        "white": "#1f1f1f",  # Archipelago's "white" is ordinary text, so on Light it is dark.
        "orange": "#b04a00",
        "slateblue": "#4659bd",
        "salmon": "#b8432f",
    },
}

_HEX = re.compile(r"#[0-9a-f]{6}")


def valid_color(value: object) -> bool:
    return isinstance(value, str) and _HEX.fullmatch(value) is not None


@dataclass(frozen=True)
class Appearance:
    theme: str = "system"
    colors: Mapping[str, Mapping[str, str]] = field(default_factory=dict)  # base -> color name -> "#rrggbb"
    font_family: str = ""  # "" is the platform's default font
    font_size: int = 0  # 0 is the platform's default size

    def base(self, system: str) -> str:
        """Dark or Light: the chosen one, or `system` when following the system."""
        return system if self.theme == "system" else self.theme


DEFAULT_APPEARANCE = Appearance()


def resolve(base: str, overrides: Mapping[str, str] | None = None) -> dict[str, str]:
    """Every color name for a base, with your changes on top, and the derived interface colors."""
    changes = {name: value for name, value in (overrides or {}).items() if name in EDITABLE and valid_color(value)}
    colors = _BASE_COLORS[base] | changes
    colors.setdefault("in_logic", colors["text"])
    text, panel, background = colors["text"], colors["panel"], colors["background"]
    colors["alternate"] = mix(panel, text, 0.04)
    colors["placeholder"] = mix(text, panel, 0.45)
    colors["disabled"] = mix(text, background, 0.5)
    colors["selected_text"] = max(("#ffffff", "#000000"), key=lambda candidate: contrast(candidate, colors["accent"]))
    return colors


def base_colors(base: str) -> dict[str, str]:
    """What each editable color is when you haven't changed it."""
    return {name: value for name, value in resolve(base).items() if name in EDITABLE}


def mix(a: str, b: str, amount: float) -> str:
    """`a` moved `amount` of the way towards `b`."""
    channels = (round(x + (y - x) * amount) for x, y in zip(_rgb(a), _rgb(b), strict=True))
    return "#" + "".join(f"{channel:02x}" for channel in channels)


def contrast(a: str, b: str) -> float:
    """WCAG contrast ratio, from 1 (identical) to 21 (black on white)."""
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def _rgb(color: str) -> tuple[int, int, int]:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def _luminance(color: str) -> float:
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in (x / 255 for x in _rgb(color))]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]
