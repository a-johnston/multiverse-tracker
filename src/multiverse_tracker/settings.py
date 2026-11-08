"""Persistent app settings stored as JSON."""

from __future__ import annotations

import json
import logging
import os
import tempfile
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

__all__ = ["AppSettings", "load", "players_path", "save"]

log = logging.getLogger(__name__)


@dataclass
class AppSettings:
    last_address: str = ""
    last_name: str = ""
    archipelago_dir: str = ""
    players_dir: str = ""
    approved_versions: dict[str, str] = field(default_factory=dict)


def players_path(s: AppSettings) -> Path:
    return Path(s.players_dir) if s.players_dir else Path(s.archipelago_dir) / "Players"


def load(path: str | os.PathLike[str]) -> AppSettings:
    """Load settings; a missing or corrupt file yields defaults (corruption is logged)."""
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

    defaults = AppSettings()
    values = AppSettings()
    for f in fields(AppSettings):
        v = raw.get(f.name)
        default = getattr(defaults, f.name)
        if isinstance(default, list):
            ok = isinstance(v, list) and all(isinstance(x, str) for x in v)
        elif isinstance(default, dict):
            ok = isinstance(v, dict) and all(isinstance(k, str) and isinstance(x, str) for k, x in v.items())
        else:
            ok = isinstance(v, str)
        if ok:
            setattr(values, f.name, v.copy() if isinstance(v, (list, dict)) else v)
        elif f.name in raw:
            log.warning("Ignoring invalid %r in settings file %s", f.name, p)
            setattr(values, f.name, getattr(defaults, f.name))
    return values


def save(path: str | os.PathLike[str], value: AppSettings) -> None:
    """Atomically write settings (temp file in the same directory, then replace)."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=p.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(asdict(value), fh, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
