"""Download verified, version-matched Archipelago source and activate it in a worker."""

from __future__ import annotations

import atexit
import hashlib
import os
import re
import shutil
import sys
import tarfile
import tempfile
import urllib.request
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, cast

if TYPE_CHECKING:
    from multiverse_tracker.engine.logic import LogicEngine

# A development/typecheck pin only. The application reads the user's installed version.
AP_VERSION = "0.6.8"
AP_DIRNAME = f"archipelago-{AP_VERSION}"
APPROVED = {
    "0.6.7": "5310385792dced7efe74ae124a49cc0ded0adfa5a1c1daa0a5f0cc7dbc4bbd4e",
    "0.6.8": "2e957e6cd466d311a3db05f71d4a7525c71858ddfe0eebb7465380a1fa80c3ff",
}


class _CachedPath(Protocol):
    cached_path: str


class _APSettings(Protocol):
    skip_autosave: bool


class _APPaths(Protocol):
    user_path: Callable[..., str]


class _SettingsGetter(Protocol):
    _cache: Any


class _PersistentLoad(Protocol):
    storage: dict


class BootstrapError(Exception):
    pass


class UnapprovedVersion(BootstrapError):
    def __init__(self, version: str, sha256: str):
        self.version, self.sha256 = version, sha256
        super().__init__(f"Archipelago {version} requires approval (SHA-256 {sha256}).")


def download(url: str, dest: Path) -> None:
    try:
        with urllib.request.urlopen(url, timeout=60) as response, dest.open("wb") as out:
            shutil.copyfileobj(response, out)
    except OSError as e:
        raise BootstrapError(f"Could not download {url}: {e}") from e


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _extract_stripped(archive: Path, dest: Path) -> None:
    """Extract a tarball into dest, dropping its single top-level folder."""
    with tarfile.open(archive) as tar:
        members = []
        for member in tar.getmembers():
            _, _, rest = member.name.partition("/")
            if rest:
                member.name = rest
                members.append(member)
        tar.extractall(dest, members=members, filter="data")


def ensure_archipelago(
    data: Path, version: str, approved: Mapping[str, str], fetch: Callable[[str, Path], None] = download
) -> Path:
    if not re.fullmatch(r"\d+(?:\.\d+)+", version):
        raise BootstrapError(f"Invalid Archipelago version: {version!r}")
    target = data / f"archipelago-{version}"
    if target.is_dir():
        return target
    url = f"https://github.com/ArchipelagoMW/Archipelago/archive/refs/tags/{version}.tar.gz"
    data.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=data, prefix=".archipelago-") as tmp_name:
        tmp = Path(tmp_name)
        archive = tmp / "archipelago.tar.gz"
        fetch(url, archive)
        actual = _sha256(archive)
        if version not in approved:
            raise UnapprovedVersion(version, actual)
        if actual != approved[version]:
            raise BootstrapError(f"sha256 mismatch for {url}: expected {approved[version]}, got {actual}")
        staging = tmp / target.name
        try:
            _extract_stripped(archive, staging)
            staging.rename(target)
        except (tarfile.TarError, OSError) as e:
            raise BootstrapError(f"Could not extract {url}: {e}") from e
    return target


def _user_worlds_directory(archipelago_dir: Path) -> Path:
    """Present both user folders to AP's single-directory .apworld loader."""
    folders = [folder for name in ("worlds", "custom_worlds") if (folder := archipelago_dir / name).is_dir()]
    if len(folders) == 1:
        return folders[0]

    # Keep the merged directory alive for lazy imports/resources inside .apworlds.
    staging = tempfile.TemporaryDirectory(prefix="mvt-apworlds-")
    try:
        directory = Path(staging.name)
        seen: set[str] = set()
        for folder in folders:
            for source in sorted(folder.iterdir()):
                if source.name.startswith(("_", ".")) or not source.name.endswith(".apworld") or not source.is_file():
                    continue
                key = source.name.casefold()
                if key in seen:
                    continue  # Keep the existing worlds/ copy when both folders contain the same archive name.
                seen.add(key)
                target = directory / source.name
                try:
                    target.symlink_to(source.absolute())
                except OSError:
                    shutil.copyfile(source, target)  # E.g. Windows without symlink privileges.
    except BaseException:
        staging.cleanup()
        raise
    atexit.register(staging.cleanup)
    return directory


def activate(ap: Path, data: Path, archipelago_dir: Path) -> None:
    """Call before AP imports; read user worlds without owning the user's host.yaml."""
    os.environ["SKIP_REQUIREMENTS_UPDATE"] = "1"
    if str(ap) not in sys.path:
        sys.path.insert(0, str(ap))
    import settings
    import Utils

    cast(_APSettings, settings).skip_autosave = True
    cast(_CachedPath, Utils.local_path).cached_path = str(ap)
    cast(_CachedPath, Utils.home_path).cached_path = str(data)
    cast(_CachedPath, Utils.cache_path).cached_path = str(data / "cache")
    data.mkdir(parents=True, exist_ok=True)
    user_worlds = _user_worlds_directory(archipelago_dir)

    def user_path(*path: str) -> str:
        # AP scans this directory with its normal manifest/version checks. Its bundled worlds
        # are still loaded directly from the managed source tree.
        if path and path[0] in {"worlds", "custom_worlds"}:
            return str(user_worlds.joinpath(*path[1:]))
        # CommonClient explicitly persists addresses and name groups in tracker data.
        root = data if path and path[0] == "_persistent_storage.yaml" else archipelago_dir
        return str(root.joinpath(*path))

    cast(_APPaths, Utils).user_path = user_path
    cast(_CachedPath, Utils.user_path).cached_path = str(archipelago_dir)
    cast(_PersistentLoad, Utils.persistent_load).storage = {}

    # get_settings() explicitly creates host.yaml when missing, even with autosave
    # disabled. Seed its cache first and read existing settings without that fallback.
    getter = cast(_SettingsGetter, settings.get_settings)
    getter._cache = settings.Settings(None)
    for filename in ("options.yaml", "host.yaml"):
        path = archipelago_dir / filename
        if path.is_file():
            getter._cache = settings.Settings(str(path))
            break


def bootstrap_engine(players_dir: Path | None = None) -> LogicEngine:
    from multiverse_tracker.ap.install import read_version
    from multiverse_tracker.engine.logic import LogicEngine
    from multiverse_tracker.paths import data_dir
    from multiverse_tracker.settings import load, players_path

    data = data_dir()
    config = load(data / "settings.json")
    folder = Path(config.archipelago_dir)
    version = read_version(folder)
    activate(ensure_archipelago(data, version, APPROVED | config.approved_versions, fetch=download), data, folder)
    return LogicEngine(players_dir or players_path(config))
