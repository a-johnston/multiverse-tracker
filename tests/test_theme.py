from multiverse_tracker import theme
from multiverse_tracker.theme import Appearance


def test_in_logic_follows_the_text_color_until_changed():
    assert theme.resolve("dark", {"text": "#aabbcc"})["in_logic"] == "#aabbcc"
    assert theme.resolve("dark", {"text": "#aabbcc", "in_logic": "#00ff00"})["in_logic"] == "#00ff00"
    assert theme.base_colors("light")["in_logic"] == theme.base_colors("light")["text"]


def test_only_editable_valid_colors_override():
    colors = theme.resolve("dark", {"plum": "#000000", "hinted": "red", "glitched": "#ABCDEF"})
    assert colors["plum"] == theme.resolve("dark")["plum"]  # Console colors follow the theme.
    assert colors["hinted"] == theme.resolve("dark")["hinted"] and colors["glitched"] == theme.resolve("dark")["glitched"]


def test_derived_colors_follow_the_interface_colors():
    colors = theme.resolve("light", {"accent": "#ffff00", "panel": "#000000", "text": "#ffffff"})
    assert colors["selected_text"] == "#000000"  # Black reads better than white on yellow.
    assert colors["placeholder"] == theme.mix("#ffffff", "#000000", 0.45)
    assert theme.mix("#000000", "#ffffff", 0.5) == "#808080"


def test_system_appearance_uses_the_system_base():
    assert Appearance("system").base("light") == "light"
    assert Appearance("dark").base("light") == "dark"
