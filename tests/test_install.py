import json

import pytest

from multiverse_tracker.ap.install import InstallError, read_version


def test_manifest_version(tmp_path):
    (tmp_path / "manifest.json").write_text(json.dumps({"buildtime": "x", "hashes": {}, "version": [0, 6, 8]}))
    assert read_version(tmp_path) == "0.6.8"


def test_source_checkout_version(tmp_path):
    (tmp_path / "Utils.py").write_text('__version__ = "0.6.9"\n')
    assert read_version(tmp_path) == "0.6.9"


def test_not_an_install(tmp_path):
    with pytest.raises(InstallError, match="doesn't look like an Archipelago install"):
        read_version(tmp_path)


@pytest.mark.parametrize("content", ['{"version": "0.6.8"}', "{bad json", '{"version": []}', '{"version": [true, 6, 8]}'])
def test_bad_manifest(tmp_path, content):
    (tmp_path / "manifest.json").write_text(content)
    with pytest.raises(InstallError):
        read_version(tmp_path)
