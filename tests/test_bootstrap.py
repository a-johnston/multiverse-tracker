import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest
from ap_helpers import pack_world

from multiverse_tracker.ap.bootstrap import AP_VERSION, APPROVED, BootstrapError, UnapprovedVersion, ensure_archipelago


def archive_bytes():
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as tar:
        info = tarfile.TarInfo("Archipelago-9.9.9/hello.txt")
        info.size = 5
        tar.addfile(info, io.BytesIO(b"hello"))
    return data.getvalue()


def test_unknown_version_reports_hash_and_extracts_nothing(tmp_path):
    data = archive_bytes()

    def fetch(url, dest):
        assert url.endswith("/9.9.9.tar.gz")
        dest.write_bytes(data)

    with pytest.raises(UnapprovedVersion) as raised:
        ensure_archipelago(tmp_path, "9.9.9", {}, fetch=fetch)
    assert raised.value.version == "9.9.9"
    assert raised.value.sha256 == hashlib.sha256(data).hexdigest()
    assert not (tmp_path / "archipelago-9.9.9").exists()


def test_approved_unknown_version_extracts(tmp_path):
    data = archive_bytes()

    def fetch(url, dest):
        dest.write_bytes(data)

    target = ensure_archipelago(tmp_path, "9.9.9", {"9.9.9": hashlib.sha256(data).hexdigest()}, fetch=fetch)
    assert (target / "hello.txt").read_bytes() == b"hello"


def test_rejects_hash_mismatch(tmp_path):
    def fetch(url, dest):
        dest.write_bytes(b"not the release")

    with pytest.raises(BootstrapError, match="sha256"):
        ensure_archipelago(tmp_path, "0.6.8", APPROVED, fetch=fetch)
    assert not list(tmp_path.glob("archipelago-*"))


def test_second_call_does_not_fetch(ap_home):
    def fail(url, dest):
        raise AssertionError("fetched twice")

    assert ensure_archipelago(ap_home, "0.6.8", APPROVED, fetch=fail).is_dir()


def test_imports_without_kivy(ap_home):
    code = (
        "import sys, multiverse_tracker.ap.bootstrap as b, pathlib, os, json;"
        "d = pathlib.Path(os.environ['MULTIVERSE_TRACKER_HOME']);"
        "u = pathlib.Path(json.loads((d / 'settings.json').read_text())['archipelago_dir']);"
        "b.activate(b.ensure_archipelago(d, '0.6.8', b.APPROVED), d, u);"
        "import Generate, CommonClient, MultiServer, worlds;"
        "from worlds.AutoWorld import AutoWorldRegister as R;"
        "assert 'kivy' not in sys.modules;"
        "assert 'MVT Test World' in R.world_types, worlds.failed_world_loads"
    )
    subprocess.run([sys.executable, "-c", code], check=True, env={**os.environ, "MULTIVERSE_TRACKER_HOME": str(ap_home)})


def test_bootstrap_uses_release_override_without_moving_data(ap_home, ap_folder, tmp_path):
    data = tmp_path / "Library" / "Application Support" / "Archipelago"
    shutil.copytree(ap_folder, data)
    manifest = '{"version": [0, 6, 7]}'
    (data / "manifest.json").write_text(manifest)

    tracker = tmp_path / "tracker"
    tracker.mkdir()
    source_dir = f"archipelago-{AP_VERSION}"
    (tracker / source_dir).symlink_to(ap_home / source_dir, target_is_directory=True)
    (tracker / "settings.json").write_text(
        json.dumps(
            {
                "archipelago_dir": "~/Library/Application Support/Archipelago/",
                "archipelago_release": AP_VERSION,
            }
        )
    )
    code = """
from pathlib import Path
from multiverse_tracker.ap.bootstrap import bootstrap_engine
engine = bootstrap_engine()
import Utils
from worlds.AutoWorld import AutoWorldRegister
folder = Path.home() / 'Library' / 'Application Support' / 'Archipelago'
assert Utils.__version__ == '0.6.8'
assert engine.players_dir == folder / 'Players'
assert Path(Utils.user_path('worlds')) == folder / 'worlds'
assert 'MVT Test World' in AutoWorldRegister.world_types
"""
    subprocess.run(
        [sys.executable, "-c", code],
        check=True,
        env={**os.environ, "HOME": str(tmp_path), "USERPROFILE": str(tmp_path), "MULTIVERSE_TRACKER_HOME": str(tracker)},
    )
    assert (data / "manifest.json").read_text() == manifest


def test_worlds_load_from_archipelago_folder(activated):
    from worlds.AutoWorld import AutoWorldRegister

    assert "MVT Test World" in AutoWorldRegister.world_types


@pytest.mark.parametrize("ap_version", ["0.6.7", AP_VERSION], indirect=True)
@pytest.mark.parametrize("both", [False, True], ids=["custom_only", "both_folders"])
def test_loads_custom_worlds_alongside_worlds(ap_home, ap_folder, ap_version, tmp_path, both):
    install = tmp_path / "Archipelago"
    custom = install / "custom_worlds"
    custom.mkdir(parents=True)
    for filename in ("mvt_testworld.apworld", "mvt_brk.apworld"):
        (custom / filename).write_bytes((ap_folder / "worlds" / filename).read_bytes())
    if both:
        regular = install / "worlds"
        regular.mkdir()
        source = tmp_path / "mvt_other"
        source.mkdir()
        fixture = Path(__file__).parent / "fixtures" / "worlds" / "mvt_testworld"
        for filename in ("__init__.py", "archipelago.json"):
            (source / filename).write_text((fixture / filename).read_text().replace("MVT Test World", "MVT Other World"))
        (regular / "mvt_other.apworld").write_bytes(pack_world(source))
        (custom / "mvt_other.apworld").write_bytes(b"duplicate filename from custom_worlds should not be opened")

    def snapshot():
        return {path.relative_to(install): path.read_bytes() if path.is_file() else None for path in install.rglob("*")}

    before = snapshot()
    code = """
import sys
from pathlib import Path
from multiverse_tracker.ap.bootstrap import activate
activate(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]))
from worlds import network_data_package
from worlds.AutoWorld import AutoWorldRegister
from multiverse_tracker.engine.logic import LogicEngine, LoadProblem
for game in sys.argv[4:]:
    assert game in AutoWorldRegister.world_types, game
    assert game in network_data_package['games'], game
result = LogicEngine(Path(sys.argv[3]) / 'Players').load_slot('Alice', 'Broken Demo Quest', {}, None)
assert result.problem is LoadProblem.no_world and "'mvt_brk'" in result.message, result
"""
    games = ["Archipelago", "MVT Test World"] + (["MVT Other World"] if both else [])
    subprocess.run(
        [sys.executable, "-c", code, str(ap_home / f"archipelago-{ap_version}"), str(tmp_path / "tracker"), str(install), *games],
        check=True,
        capture_output=True,
    )
    assert snapshot() == before


def test_worlds_merge_works_without_symlinks(tmp_path, monkeypatch):
    from multiverse_tracker.ap.bootstrap import _user_worlds_directory

    def unsupported(*args):
        raise OSError("symlinks unavailable")

    (tmp_path / "worlds").mkdir()
    custom = tmp_path / "custom_worlds"
    custom.mkdir()
    (custom / "sample.apworld").write_bytes(b"archive bytes")
    monkeypatch.setattr(Path, "symlink_to", unsupported)
    staged = _user_worlds_directory(tmp_path)
    assert (staged / "sample.apworld").read_bytes() == b"archive bytes"
    assert not (tmp_path / "worlds" / "sample.apworld").exists()


def test_activate_without_host_and_persistence_leave_user_folder_untouched(ap_home, tmp_path):
    user, data = tmp_path / "user", tmp_path / "tracker"
    user.mkdir()
    data.mkdir()
    (user / "manifest.json").write_text('{"version": [0, 6, 8]}')
    before = {p.name: p.read_bytes() for p in user.iterdir()}
    code = """
import sys
from pathlib import Path
from multiverse_tracker.ap.bootstrap import activate
activate(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]))
import settings, Utils
assert settings.get_settings().generator
Utils.persistent_store("client", "last_server_address", "host:1234")
assert Utils.persistent_load()["client"]["last_server_address"] == "host:1234"
"""
    subprocess.run(
        [sys.executable, "-c", code, str(ap_home / "archipelago-0.6.8"), str(data), str(user)], check=True, capture_output=True
    )
    assert {p.name: p.read_bytes() for p in user.iterdir() if p.is_file()} == before


def test_user_folder_untouched(activated, ap_folder):
    from multiverse_tracker.engine.logic import LogicEngine

    def snapshot():
        return {
            str(p.relative_to(ap_folder)): (p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
            for p in ap_folder.rglob("*")
        }

    before = snapshot()
    LogicEngine(ap_folder / "Players").prepare()
    assert snapshot() == before
    assert (ap_folder / "host.yaml").read_text() == "# sentinel"
