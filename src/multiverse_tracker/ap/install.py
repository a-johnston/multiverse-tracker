"""Read an installed Archipelago version without importing any of its code."""

import json
import re
from pathlib import Path


class InstallError(Exception):
    pass


def read_version(folder: Path) -> str:
    """The version of a packaged install (manifest.json) or a source checkout (Utils.py)."""
    message = f"{folder} doesn't look like an Archipelago install."
    manifest = _read_text(folder / "manifest.json")
    if manifest is None:
        source = _read_text(folder / "Utils.py") or ""
        match = re.search(r"""^__version__\s*=\s*["']([^"']+)["']""", source, re.MULTILINE)
        if match and re.fullmatch(r"\d+(?:\.\d+)+", match[1]):
            return match[1]
        raise InstallError(message)
    try:
        raw = json.loads(manifest)
        version = raw.get("version") if isinstance(raw, dict) else None
        if not isinstance(version, list) or not version or not all(type(n) is int and n >= 0 for n in version):
            raise ValueError("version must be an array of non-negative integers")
        return ".".join(map(str, version))
    except ValueError as e:
        raise InstallError(f"{message} Invalid manifest.json: {e}") from e


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None
