import os
import shutil
import subprocess
import sys
import zipfile

import pytest

from multiverse_tracker.ap.bootstrap import (
    BootstrapError,
    ensure_archipelago,
    sync_worlds,
)


def test_rejects_hash_mismatch(tmp_path):
    def fake_fetch(url, dest):
        dest.write_bytes(b"not the release")

    with pytest.raises(BootstrapError, match="sha256"):
        ensure_archipelago(tmp_path, fetch=fake_fetch)
    assert not list(tmp_path.glob("archipelago-*"))


def test_second_call_does_not_fetch(ap_home):
    def fail(url, dest):
        raise AssertionError("fetched twice")

    assert ensure_archipelago(ap_home, fetch=fail).is_dir()


def test_sync_copies_changed_apworlds_only(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.apworld").write_bytes(b"1")
    data = tmp_path / "data"
    sync_worlds([src], data)
    assert (data / "worlds" / "a.apworld").read_bytes() == b"1"
    (src / "a.apworld").write_bytes(b"22")
    sync_worlds([src], data)
    assert (data / "worlds" / "a.apworld").read_bytes() == b"22"


def test_imports_without_kivy(ap_home):
    code = (
        "import sys, multiverse_tracker.ap.bootstrap as b, pathlib, os;"
        "d = pathlib.Path(os.environ['MULTIVERSE_TRACKER_HOME']);"
        "b.activate(b.ensure_archipelago(d), d);"
        "import Generate, CommonClient, MultiServer, worlds;"
        "from worlds.AutoWorld import AutoWorldRegister as R;"
        "assert 'kivy' not in sys.modules;"
        "assert 'MVT Test World' in R.world_types, worlds.failed_world_loads"
    )
    subprocess.run(
        [sys.executable, "-c", code],
        check=True,
        env={**os.environ, "MULTIVERSE_TRACKER_HOME": str(ap_home)},
    )


def test_sync_packs_world_folders_and_skips_unchanged(tmp_path):
    src = tmp_path / "src"
    (src / "mygame").mkdir(parents=True)
    (src / "mygame" / "__init__.py").write_text("x = 1\n")
    (src / "notaworld").mkdir()
    data = tmp_path / "data"

    sync_worlds([src], data)
    packed = data / "worlds" / "mygame.apworld"
    assert zipfile.ZipFile(packed).namelist() == ["mygame/__init__.py"]
    assert not (data / "worlds" / "notaworld.apworld").exists()

    stamp = packed.stat().st_mtime_ns
    sync_worlds([src], data)
    assert packed.stat().st_mtime_ns == stamp

    (src / "mygame" / "__init__.py").write_text("x = 2\n")
    sync_worlds([src], data)
    assert zipfile.ZipFile(packed).read("mygame/__init__.py") == b"x = 2\n"


def test_sync_skips_and_reports_a_missing_folder(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.apworld").write_bytes(b"1")
    gone = tmp_path / "gone"
    data = tmp_path / "data"
    assert sync_worlds([gone, src], data) == [gone]
    assert (data / "worlds" / "a.apworld").read_bytes() == b"1"


def test_sync_removes_worlds_it_installed_once_their_source_is_gone(tmp_path):
    src = tmp_path / "src"
    (src / "folder_world").mkdir(parents=True)
    (src / "folder_world" / "__init__.py").write_text("x = 1\n")
    (src / "old.apworld").write_bytes(b"1")
    data = tmp_path / "data"
    sync_worlds([src], data)
    (data / "worlds" / "placed_by_hand.apworld").write_bytes(b"mine")

    (src / "old.apworld").unlink()
    shutil.rmtree(src / "folder_world")
    sync_worlds([src], data)

    assert sorted(p.name for p in (data / "worlds").glob("*.apworld")) == [
        "placed_by_hand.apworld"
    ]


def test_sync_keeps_installed_worlds_while_a_folder_is_unavailable(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.apworld").write_bytes(b"1")
    data = tmp_path / "data"
    sync_worlds([src], data)
    src.rename(tmp_path / "unplugged")
    sync_worlds([src], data)
    assert (data / "worlds" / "a.apworld").is_file()


def test_sync_of_one_folder_leaves_another_folders_worlds_alone(tmp_path):
    """The desktop app and a bot started with --worlds-dir share data/worlds but may use different folders."""
    desktop, bot = tmp_path / "desktop", tmp_path / "bot"
    desktop.mkdir()
    bot.mkdir()
    (desktop / "d.apworld").write_bytes(b"1")
    (bot / "b.apworld").write_bytes(b"1")
    data = tmp_path / "data"
    sync_worlds([desktop], data)
    sync_worlds([bot], data)
    sync_worlds([], data)
    sync_worlds([desktop], data)
    assert sorted(p.name for p in (data / "worlds").glob("*.apworld")) == [
        "b.apworld",
        "d.apworld",
    ]
    (bot / "b.apworld").unlink()
    sync_worlds([bot], data)
    assert sorted(p.name for p in (data / "worlds").glob("*.apworld")) == ["d.apworld"]
