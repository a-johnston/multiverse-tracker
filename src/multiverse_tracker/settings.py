from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, field, fields
from os.path import expanduser
from pathlib import Path

from multiverse_tracker import theme
from multiverse_tracker.fuzzy import DEFAULT_SCORE_PERCENT, MAX_SCORE_PERCENT, MIN_SCORE_PERCENT, SearchOptions
from multiverse_tracker.storage import atomic_json
from multiverse_tracker.theme import Appearance

__all__ = ["AppSettings", "load", "players_path", "save"]

log = logging.getLogger(__name__)


@dataclass
class AppSettings:
    last_address: str = ""
    last_name: str = ""
    archipelago_dir: str = ""
    archipelago_release: str = ""
    players_dir: str = ""
    approved_versions: dict[str, str] = field(default_factory=dict)
    fuzzy_search: bool = True
    fuzzy_min_score: int = DEFAULT_SCORE_PERCENT
    fuzzy_require_all_terms: bool = False
    theme: str = "system"
    theme_colors: dict[str, dict[str, str]] = field(default_factory=dict)  # Changes to each base's colors.
    font_family: str = ""
    font_size: int = 0

    @property
    def appearance(self) -> Appearance:
        return Appearance(
            self.theme, {base: dict(colors) for base, colors in self.theme_colors.items()}, self.font_family, self.font_size
        )

    @appearance.setter
    def appearance(self, value: Appearance) -> None:
        self.theme = value.theme
        self.theme_colors = {base: dict(colors) for base, colors in value.colors.items() if colors}
        self.font_family, self.font_size = value.font_family, value.font_size

    @property
    def search_options(self) -> SearchOptions:
        return SearchOptions(self.fuzzy_search, self.fuzzy_min_score, self.fuzzy_require_all_terms)

    @search_options.setter
    def search_options(self, options: SearchOptions) -> None:
        self.fuzzy_search = options.fuzzy
        self.fuzzy_min_score = options.min_score
        self.fuzzy_require_all_terms = options.require_all_terms


def players_path(s: AppSettings) -> Path:
    return Path(expanduser(s.players_dir)) if s.players_dir else Path(expanduser(s.archipelago_dir)) / "Players"


def _valid(name: str, value: object, default: object) -> bool:
    if name == "fuzzy_min_score":
        return type(value) is int and MIN_SCORE_PERCENT <= value <= MAX_SCORE_PERCENT
    if name == "theme":
        return value in theme.MODES
    if name == "theme_colors":
        return isinstance(value, dict) and all(
            base in theme.BASES and isinstance(colors, dict) and all(map(theme.valid_color, colors.values()))
            for base, colors in value.items()
        )
    if name == "font_size":
        return type(value) is int and (value == 0 or theme.MIN_FONT_SIZE <= value <= theme.MAX_FONT_SIZE)
    if isinstance(default, dict):
        return isinstance(value, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in value.items())
    return type(value) is type(default)


def load(path: str | os.PathLike[str]) -> AppSettings:
    """Load settings. A missing or corrupt file yields defaults, and an invalid field keeps its default (both logged)."""
    p = Path(path)
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return AppSettings()
    except (OSError, ValueError) as e:
        log.warning("Could not read settings from %s (%s); using defaults", p, e)
        return AppSettings()
    if not isinstance(raw, dict):
        log.warning("Settings file %s is not a JSON object; using defaults", p)
        return AppSettings()
    values = AppSettings()
    for f in fields(AppSettings):
        if f.name not in raw:
            continue
        if _valid(f.name, raw[f.name], getattr(values, f.name)):
            setattr(values, f.name, raw[f.name])
        else:
            log.warning("Ignoring invalid %r in settings file %s", f.name, p)
    return values


def save(path: str | os.PathLike[str], value: AppSettings) -> None:
    atomic_json(Path(path), asdict(value))
