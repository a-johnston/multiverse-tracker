import logging

from multiverse_tracker.settings import AppSettings, load, save


def test_defaults():
    s = AppSettings()
    assert (s.last_address, s.last_name, s.players_dir) == ("", "", "")
    assert s.worlds_dirs == []


def test_settings_round_trip(tmp_path):
    path = tmp_path / "sub" / "settings.json"
    value = AppSettings(
        last_address="archipelago.gg:57814",
        last_name="Adam",
        worlds_dirs=["/a", "/b"],
        players_dir="/players",
    )
    save(path, value)
    loaded = load(path)
    assert loaded == value
    assert loaded.last_address == "archipelago.gg:57814"
    assert loaded.last_name == "Adam"
    assert list(tmp_path.joinpath("sub").iterdir()) == [path]  # no temp files left


def test_missing_file_loads_defaults(tmp_path):
    assert load(tmp_path / "nope.json") == AppSettings()


def test_corrupt_settings_load_defaults(tmp_path, caplog):
    path = tmp_path / "settings.json"
    path.write_text("{not json", encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        assert load(path) == AppSettings()
    assert caplog.records


def test_wrong_types_fall_back_per_field(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(
        '{"last_name": 5, "last_address": "x:1", "worlds_dirs": "oops", "extra": 1}',
        encoding="utf-8",
    )
    s = load(path)
    assert s.last_address == "x:1"
    assert s.last_name == ""
    assert s.worlds_dirs == []
