"""Resolve the Archipelago data folder and managed release without importing AP."""

import json
import re
from os.path import expanduser
from pathlib import Path


class InstallError(Exception):
    pass


def is_release_tag(version: str) -> bool:
    return re.fullmatch(r"[0-9]+(?:\.[0-9]+)+", version) is not None


def resolve_runtime(folder: str, release: str = "") -> tuple[Path, str]:
    """Keep user data separate from the optional override of the managed release."""
    if not folder:
        raise InstallError("Choose an Archipelago data folder.")
    path = Path(expanduser(folder))
    if not release:
        return path, read_version(path)
    try:
        if not path.is_dir():
            raise InstallError(f"Archipelago data folder does not exist: {path}")
    except OSError as e:
        raise InstallError(f"Could not access Archipelago data folder: {path}") from e
    if not is_release_tag(release):
        raise InstallError("Choose Auto-detect or enter a release tag such as 0.6.8.")
    return path, release


def read_version(folder: Path) -> str:
    """The version of a packaged install (manifest.json) or a source checkout (Utils.py)."""
    message = f"{folder} doesn't look like an Archipelago install."
    manifest = _read_text(folder / "manifest.json")
    if manifest is None:
        source = _read_text(folder / "Utils.py") or ""
        match = re.search(r"""^__version__\s*=\s*["']([^"']+)["']""", source, re.MULTILINE)
        if match and is_release_tag(match[1]):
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
