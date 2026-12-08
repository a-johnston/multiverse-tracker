import logging

import pytest

from multiverse_tracker.settings import AppSettings, load, players_path, save


def test_defaults():
    s = AppSettings()
    assert (s.last_address, s.last_name, s.players_dir, s.archipelago_dir) == ("", "", "", "")
    assert s.approved_versions == {}


def test_settings_round_trip(tmp_path):
    path = tmp_path / "sub" / "settings.json"
    value = AppSettings(
        last_address="archipelago.gg:57814",
        last_name="Adam",
        archipelago_dir="/ap",
        archipelago_release="0.6.7",
        approved_versions={"9.9.9": "ab" * 32},
        players_dir="/players",
        fuzzy_search=False,
        fuzzy_min_score=72,
        fuzzy_require_all_terms=True,
        theme="light",
        theme_colors={"light": {"hinted": "#123456"}},
        font_family="Noto Sans",
        font_size=14,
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
    assert s.archipelago_dir == ""


@pytest.mark.parametrize("value", ["[]", '{"v": 1}', '"oops"'])
def test_invalid_approved_versions(tmp_path, caplog, value):
    path = tmp_path / "settings.json"
    path.write_text('{"approved_versions": ' + value + "}")
    assert load(path).approved_versions == {}
    assert "approved_versions" in caplog.text


@pytest.mark.parametrize("score", ["true", "10", "110", '"80"'])
def test_invalid_fuzzy_settings_use_defaults(tmp_path, score):
    path = tmp_path / "settings.json"
    path.write_text(f'{{"fuzzy_min_score": {score}, "fuzzy_search": 0, "fuzzy_require_all_terms": "false"}}')
    assert load(path).search_options == AppSettings().search_options


def test_players_path():
    from pathlib import Path

    assert players_path(AppSettings(archipelago_dir="/ap")) == Path("/ap/Players")
    assert players_path(AppSettings(archipelago_dir="/ap", players_dir="/else")) == Path("/else")


def test_old_worlds_dirs_ignored(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{"worlds_dirs": ["/old"]}')
    assert load(path) == AppSettings()


@pytest.mark.parametrize(
    "field, value",
    [
        ("theme", '"neon"'),
        ("theme_colors", '{"neon": {}}'),
        ("theme_colors", '{"dark": {"text": "white"}}'),
        ("theme_colors", '{"dark": []}'),
        ("font_size", "3"),
        ("font_size", "true"),
        ("font_family", "5"),
    ],
)
def test_invalid_appearance_settings_use_defaults(tmp_path, caplog, field, value):
    path = tmp_path / "settings.json"
    path.write_text(f'{{"{field}": {value}}}')
    assert load(path).appearance == AppSettings().appearance
    assert field in caplog.text


def test_appearance_round_trips_and_drops_empty_changes():
    from multiverse_tracker.theme import Appearance

    s = AppSettings()
    s.appearance = Appearance("dark", {"dark": {"text": "#ffffff"}, "light": {}}, "Mono", 12)
    assert s.theme_colors == {"dark": {"text": "#ffffff"}}
    assert s.appearance == Appearance("dark", {"dark": {"text": "#ffffff"}}, "Mono", 12)
