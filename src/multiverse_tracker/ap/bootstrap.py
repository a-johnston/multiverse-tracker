"""Download, verify and activate the pinned Archipelago source so it imports as a library."""

import hashlib
import io
import os
import shutil
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Protocol, cast

from multiverse_tracker.storage import atomic_json, read_json

AP_VERSION = "0.6.8"
AP_URL = f"https://github.com/ArchipelagoMW/Archipelago/archive/refs/tags/{AP_VERSION}.tar.gz"
AP_SHA256 = "2e957e6cd466d311a3db05f71d4a7525c71858ddfe0eebb7465380a1fa80c3ff"
AP_DIRNAME = f"archipelago-{AP_VERSION}"
_MANIFEST = ".mvt-synced.json"


class _CachedPath(Protocol):
    """The cache_argsless function attribute omitted from AP's annotations."""

    cached_path: str


class _APSettings(Protocol):
    skip_autosave: bool


class BootstrapError(Exception):
    pass


def download(url: str, dest: Path) -> None:
    try:
        with (
            urllib.request.urlopen(url, timeout=60) as response,
            dest.open("wb") as out,
        ):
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


def ensure_archipelago(data: Path, fetch: Callable[[str, Path], None] = download) -> Path:
    """Return the Archipelago source dir under data, downloading and verifying it if missing."""
    target = data / AP_DIRNAME
    if target.is_dir():
        return target
    data.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=data, prefix=".archipelago-") as tmp_name:
        tmp = Path(tmp_name)
        archive = tmp / "archipelago.tar.gz"
        fetch(AP_URL, archive)
        actual = _sha256(archive)
        if actual != AP_SHA256:
            raise BootstrapError(f"sha256 mismatch for {AP_URL}: expected {AP_SHA256}, got {actual}")
        staging = tmp / AP_DIRNAME
        try:
            _extract_stripped(archive, staging)
        except (tarfile.TarError, OSError) as e:
            raise BootstrapError(f"Could not extract {AP_URL}: {e}") from e
        staging.rename(target)
    return target


def _unchanged(src: Path, dst: Path) -> bool:
    if not dst.is_file():
        return False
    a, b = src.stat(), dst.stat()
    return a.st_size == b.st_size and a.st_mtime_ns == b.st_mtime_ns


def _pack_world_folder(folder: Path) -> bytes:
    """Zip a world folder into .apworld bytes. Deterministic, so unchanged worlds compare equal."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(folder.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                info = zipfile.ZipInfo(
                    f"{folder.name}/{path.relative_to(folder).as_posix()}",
                    (1980, 1, 1, 0, 0, 0),
                )
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o644 << 16
                zf.writestr(info, path.read_bytes())
    return buffer.getvalue()


def missing_worlds_message(missing: Iterable[Path]) -> str:
    folders = ", ".join(str(path) for path in missing)
    return f"These world folders weren't found, so their worlds weren't updated: {folders}."


def sync_worlds(sources: Iterable[Path], data: Path) -> list[Path]:
    """Install .apworld files and world folders from sources into data/worlds, skipping unchanged ones.

    Archipelago only loads folder worlds from its own source tree; a user worlds folder takes
    .apworld archives, so world folders are packed into one.

    A world is removed once the folder it came from no longer holds it, or an old version would keep
    loading. Only a folder scanned in this call can remove anything: the desktop app and a bot given
    --worlds-dir may use different folders, and an unplugged drive shouldn't uninstall its worlds. So
    worlds from a folder taken out of the settings, and files placed in data/worlds by hand, stay.
    Returns the sources that weren't found.
    """
    worlds = data / "worlds"
    worlds.mkdir(parents=True, exist_ok=True)
    manifest = worlds / _MANIFEST
    previous = read_json(manifest, {})
    previous = previous if isinstance(previous, dict) else {}
    installed: dict[str, str] = {}
    scanned, missing = set(), []
    for source in sources:
        if not source.is_dir():
            missing.append(source)
            continue
        scanned.add(str(source))
        for entry in sorted(source.iterdir()):
            if entry.name.startswith((".", "_")):
                continue
            dest = worlds / (entry.name if entry.is_file() else f"{entry.name}.apworld")
            if entry.is_file() and entry.suffix == ".apworld":
                installed[dest.name] = str(source)
                if not _unchanged(entry, dest):
                    shutil.copy2(entry, dest)
            elif entry.is_dir() and (entry / "__init__.py").is_file():
                installed[dest.name] = str(source)
                packed = _pack_world_folder(entry)
                if not dest.is_file() or dest.read_bytes() != packed:
                    dest.write_bytes(packed)
    for name, source in previous.items():
        if name in installed:
            continue
        if source in scanned:
            (worlds / Path(name).name).unlink(missing_ok=True)
        else:
            installed[name] = source
    atomic_json(manifest, installed)
    return missing


def activate(ap: Path, data: Path) -> None:
    """Make Archipelago importable, with its user data under data. Call before importing worlds."""
    os.environ["SKIP_REQUIREMENTS_UPDATE"] = "1"
    if str(ap) not in sys.path:
        sys.path.insert(0, str(ap))
    import settings
    import Utils

    # We read AP defaults but never own host.yaml. In particular, don't install
    # AP's process-exit autosave hook in a library worker or a test interpreter.
    cast(_APSettings, settings).skip_autosave = True  # AP infers Literal[False] for this mutable flag.

    # AP's cache_argsless decorator adds cached_path to these functions at runtime.
    cast(_CachedPath, Utils.local_path).cached_path = str(ap)
    cast(_CachedPath, Utils.user_path).cached_path = str(data)
    cast(_CachedPath, Utils.home_path).cached_path = str(data)
