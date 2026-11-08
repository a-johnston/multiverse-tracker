import hashlib
import io
import os
import subprocess
import sys
import tarfile

import pytest

from multiverse_tracker.ap.bootstrap import APPROVED, BootstrapError, UnapprovedVersion, ensure_archipelago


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


def test_worlds_load_from_archipelago_folder(activated):
    from worlds.AutoWorld import AutoWorldRegister

    assert "MVT Test World" in AutoWorldRegister.world_types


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
