"""Persistent app settings stored as JSON."""

from __future__ import annotations

import json
import logging
import os
import tempfile
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

__all__ = ["AppSettings", "load", "save"]

log = logging.getLogger(__name__)


@dataclass
class AppSettings:
    last_address: str = ""
    last_name: str = ""
    worlds_dirs: list[str] = field(default_factory=list)
    players_dir: str = ""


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
    values: dict[str, object] = {}
    for f in fields(AppSettings):
        v = raw.get(f.name)
        if f.name == "worlds_dirs":
            ok = isinstance(v, list) and all(isinstance(x, str) for x in v)
        else:
            ok = isinstance(v, str)
        if ok:
            values[f.name] = list(v) if isinstance(v, list) else v
        elif f.name in raw:
            log.warning("Ignoring invalid %r in settings file %s", f.name, p)
            values[f.name] = getattr(defaults, f.name)
    return AppSettings(**values)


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
