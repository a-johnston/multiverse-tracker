import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from multiverse_tracker.engine.logic import EngineError, LoadProblem, LogicEngine
from multiverse_tracker.engine.snapshot import (
    Entry,
    GoMode,
    LocationGroup,
    ReceivedItem,
)

FIXTURES = Path(__file__).parent / "fixtures"
GAME = "MVT Test World"
BASE_ID = 7_770_000
ITEM_IDS = {name: BASE_ID + i for i, name in enumerate(["Cave Key", "Left Half", "Right Half", "Lamp", "Rupee"])}
ALL_LOCATIONS = set(range(BASE_ID, BASE_ID + 11))


def received(name: str, location: int = -1, player: int = 0, flags: int = 0) -> ReceivedItem:
    return ReceivedItem(ITEM_IDS[name], location, player, flags)


def names(snap, group: LocationGroup | None = None) -> set[str]:
    return {e.name for e in snap.entries if group is None or e.group is group}


def loc_id(engine, name: str) -> int:
    return engine.world("Alice").location_name_to_id[name]


@pytest.fixture
def empty_players(tmp_path):
    folder = tmp_path / "players"
    folder.mkdir()
    return folder


def test_start_state(engine):
    snap = engine.evaluate("Alice", [], ALL_LOCATIONS)
    assert names(snap, LocationGroup.default) == {"Free 1", "Free 2"}
    assert names(snap, LocationGroup.excluded) == {"Junk Spot"}
    assert snap.stuck_count == 2
    assert snap.in_logic_ids == {loc_id(engine, n) for n in ("Free 1", "Free 2", "Junk Spot")}
    assert snap.glitched_ids == frozenset()
    assert snap.go_mode is GoMode.no


def test_item_unlocks_region(engine):
    snap = engine.evaluate("Alice", [received("Cave Key")], ALL_LOCATIONS)
    assert {"Cave 1", "Cave 2", "Cave 3"} <= names(snap)
    assert next(e for e in snap.entries if e.name == "Cave 1").region == "Cave"


def test_out_of_logic_contains_only_unchecked_nonignored_unreachable_locations(engine, world_cls, monkeypatch):
    monkeypatch.setattr(world_cls, "glitches_item_name", "Lamp", raising=False)
    world = engine.world("Alice")
    vault = loc_id(engine, "Vault 1")
    monkeypatch.setattr(world_cls, "location_id_to_alias", {vault: "The Safe"}, raising=False)
    monkeypatch.setattr(world.get_location("Cave 1"), "progress_type", world.get_location("Junk Spot").progress_type)
    missing = {loc_id(engine, name) for name in ("Free 1", "Free 2", "Cave 1", "Tower 1", "Vault 1")}
    snap = engine.evaluate("Alice", [], missing, ignored={loc_id(engine, "Free 1")}, hinted={vault})
    assert names(snap) == {"Free 2", "Tower 1"}
    assert snap.out_of_logic == (
        Entry(vault, "Vault 1 (The Safe)", "Vault", LocationGroup.out_of_logic),
        Entry(loc_id(engine, "Cave 1"), "Cave 1", "Cave", LocationGroup.excluded_out_of_logic),
    )
    assert snap.hinted_in_logic == 0
    assert (snap.in_logic_count, snap.glitched_count, snap.excluded_count, snap.ignored_count) == (1, 1, 1, 1)


def test_partial_chain_unlocks_nothing(engine):
    snap = engine.evaluate("Alice", [received("Left Half")], ALL_LOCATIONS)
    assert not {"Vault 1"} & names(snap)
    full = engine.evaluate("Alice", [received("Left Half"), received("Right Half")], ALL_LOCATIONS)
    assert {"Vault 1", "Vault 2", "Vault 3", "Vault 4"} <= names(full)


def test_only_missing_locations_are_listed(engine):
    snap = engine.evaluate("Alice", [], {loc_id(engine, "Free 2")})
    assert names(snap) == {"Free 2"}
    assert snap.stuck_count == 1


def test_evaluations_do_not_accumulate(engine):
    engine.evaluate("Alice", [received("Cave Key")], ALL_LOCATIONS)
    assert "Cave 1" not in names(engine.evaluate("Alice", [], ALL_LOCATIONS))


def test_stuck_count_ignores_ignored_and_manual(engine):
    snap = engine.evaluate(
        "Alice",
        [],
        ALL_LOCATIONS,
        ignored={loc_id(engine, "Free 1")},
        manual=["Cave Key"],
    )
    assert snap.stuck_count == 2
    assert "Free 1" not in names(snap) and "Cave 1" in names(snap)
    assert loc_id(engine, "Free 1") not in snap.in_logic_ids


def test_skipped_counts_cover_remaining_exclusions_and_ignores_without_overlap(engine):
    free, junk = (loc_id(engine, n) for n in ("Free 1", "Junk Spot"))
    snap = engine.evaluate("Alice", [], ALL_LOCATIONS, ignored={free})
    assert (snap.in_logic_count, snap.glitched_count, snap.excluded_count, snap.ignored_count) == (1, 0, 1, 1)
    snap = engine.evaluate("Alice", [], ALL_LOCATIONS - {free}, ignored={free, junk})
    assert (snap.in_logic_count, snap.excluded_count, snap.ignored_count) == (1, 0, 1)


def test_count_excluded_option(engine):
    assert engine.evaluate("Alice", [], ALL_LOCATIONS, count_excluded=True).stuck_count == 3


def test_hinted_group(engine):
    snap = engine.evaluate("Alice", [], ALL_LOCATIONS, hinted={loc_id(engine, "Free 1")})
    assert names(snap, LocationGroup.hinted) == {"Free 1"}
    assert snap.hinted_in_logic == 1


def test_hinted_out_of_logic_is_not_counted(engine):
    snap = engine.evaluate("Alice", [], ALL_LOCATIONS, hinted={loc_id(engine, "Cave 1")})
    assert names(snap, LocationGroup.hinted) == set()
    assert snap.hinted_in_logic == 0


def test_two_slots_are_independent(engine):
    engine.load_slot("Bob", GAME, {}, set(ALL_LOCATIONS))
    assert engine.evaluate("Alice", [received("Cave Key")], ALL_LOCATIONS).stuck_count == 5
    assert engine.evaluate("Bob", [], ALL_LOCATIONS).stuck_count == 2


def test_two_engines_share_nothing(engine, empty_players):
    other = LogicEngine(empty_players)
    other.prepare()
    assert other.yaml_names() == []
    assert set(engine.yaml_names()) == {"Alice", "Bob"}


def test_location_mismatch_is_reported(engine):
    assert engine.load_slot("Alice", GAME, {}, {1, 2, 3}).location_mismatch is True
    assert engine.load_slot("Alice", GAME, {}, set(ALL_LOCATIONS)).location_mismatch is False


def test_load_without_server_locations(engine):
    assert engine.load_slot("Alice", GAME, {}, None).problem is None
    assert engine.location_ids("Alice") == frozenset(ALL_LOCATIONS)


def test_options_summary_lists_options(engine):
    assert "progression_balancing:" in engine.options_summary("Alice")


def test_options_summary_displays_raw_values_and_broken_labels(engine, monkeypatch):
    class BrokenLabel:
        value = 17

        @property
        def current_option_name(self):
            raise KeyError(self.value)

    options = engine.world("Alice").options
    monkeypatch.setattr(options, "progression_balancing", 32)
    monkeypatch.setattr(options, "accessibility", BrokenLabel())
    assert {"progression_balancing: 32", "accessibility: 17"} <= set(engine.options_summary("Alice").splitlines())


def test_yaml_paths_skip_empty_documents(empty_players, activated):
    # An empty document before Alice's must not shift Bob onto a.yaml.
    (empty_players / "a.yaml").write_text("---\n---\n" + (FIXTURES / "players" / "alice.yaml").read_text())
    (empty_players / "b.yaml").write_text((FIXTURES / "players" / "bob.yaml").read_text())
    engine = LogicEngine(empty_players)
    assert engine.yaml_path("Alice") == empty_players / "a.yaml"
    assert engine.yaml_path("Bob") == empty_players / "b.yaml"


def test_assign_uses_other_yaml(engine):
    assert engine.load_slot("Bob", GAME, {}, None).problem is None
    expected = engine.options_summary("Bob")
    engine.assign("Alice", "Bob")
    assert engine.load_slot("Alice", GAME, {}, None).problem is None
    assert engine.options_summary("Alice") == expected
    assert engine.yaml_path("Bob").name == "bob.yaml"
    assert engine.yaml_path("Nobody") is None
    engine.assign("Alice", "Alice")
    assert engine.load_slot("Alice", GAME, {}, None).problem is None


def test_missing_yaml(engine):
    result = engine.load_slot("Nobody", GAME, {}, set())
    assert result.problem is LoadProblem.no_yaml
    assert "Nobody" in result.message and "Alice" in result.message


def test_unknown_game(engine, ap_folder):
    result = engine.load_slot("Alice", "No Such Game", {}, set())
    assert result.problem is LoadProblem.no_world
    assert "isn't installed" in result.message
    assert str(ap_folder / "worlds") in result.message
    assert str(ap_folder / "custom_worlds") in result.message


def test_failed_load_clears_previous_slot(engine):
    engine.load_slot("Alice", "No Such Game", {}, set())
    with pytest.raises(EngineError, match="Alice"):
        engine.evaluate("Alice", [], ALL_LOCATIONS)


def test_game_mismatch(engine):
    result = engine.load_slot("Alice", "Archipelago", {}, set())
    assert result.problem is LoadProblem.game_mismatch
    assert GAME in result.message and "Archipelago" in result.message


def test_failed_apworld_is_named(engine):
    """The world's folder name gives no hint of its game: only its manifest does."""
    import worlds

    assert "mvt_brk" in worlds.failed_world_loads
    result = engine.load_slot("Alice", "Broken Demo Quest", {}, set())
    assert result.problem is LoadProblem.no_world
    assert "mvt_brk" in result.message
    assert "mvt_no_such_package" in result.message
    assert "isn't installed" not in result.message


def test_failed_world_matches_by_name_alone(engine, monkeypatch):
    import worlds

    monkeypatch.setitem(
        worlds.failed_world_loads,
        "cool_quest",
        textwrap.dedent("""\
        Could not load world WorldSource(cool_quest.apworld):
        Traceback (most recent call last):
          File "x.py", line 1, in <module>
        ImportError: libcool.so: cannot open shared object file
        """),
    )
    result = engine.load_slot("Alice", "Cool Quest", {}, set())
    assert result.problem is LoadProblem.no_world
    assert "cool_quest" in result.message and "libcool.so" in result.message


def test_failed_world_version_reason_is_shown(engine, monkeypatch):
    import worlds

    reason = "Did not load v.apworld as its minimum core version (9, 9, 9) is higher than current."
    monkeypatch.setitem(worlds.failed_world_loads, "Versioned Quest", reason)
    result = engine.load_slot("Alice", "Versioned Quest", {}, set())
    assert result.problem is LoadProblem.no_world
    assert reason in result.message


def test_failed_bundled_world_found_through_its_source(engine, monkeypatch):
    """soe's folder name says nothing about its game. Its source does, whether or not it loaded here."""
    import worlds
    from worlds.AutoWorld import AutoWorldRegister

    monkeypatch.delitem(AutoWorldRegister.world_types, "Secret of Evermore", raising=False)
    monkeypatch.setitem(
        worlds.failed_world_loads,
        "soe",
        "ModuleNotFoundError: No module named 'pyevermizer.sub'",
    )
    result = engine.load_slot("Alice", "Secret of Evermore", {}, set())
    assert result.problem is LoadProblem.no_world
    assert "'soe'" in result.message and "'pyevermizer'" in result.message
    assert "uv tool install --force --with pyevermizer" in result.message


def test_unrelated_failed_worlds_do_not_match(engine, monkeypatch):
    import worlds

    monkeypatch.setitem(
        worlds.failed_world_loads,
        "sm",
        "ModuleNotFoundError: No module named 'requests'",
    )
    result = engine.load_slot("Alice", "Some Game", {}, set())
    assert "isn't installed" in result.message
    assert "requests" not in result.message


def test_disable_ut_respected(engine, world_cls, monkeypatch):
    monkeypatch.setattr(world_cls, "disable_ut", True, raising=False)
    result = engine.load_slot("Alice", GAME, {}, set(ALL_LOCATIONS))
    assert result.problem is LoadProblem.disabled
    assert result.message
    with pytest.raises(EngineError):
        engine.world("Alice")


def test_yamlless_world(world_cls, empty_players, monkeypatch):
    seen = []

    def interpret_slot_data(self, slot_data):
        seen.append((self.multiworld.re_gen_passthrough, slot_data))

    monkeypatch.setattr(world_cls, "ut_can_gen_without_yaml", True, raising=False)
    monkeypatch.setattr(world_cls, "interpret_slot_data", interpret_slot_data, raising=False)

    engine = LogicEngine(empty_players)
    engine.prepare()
    result = engine.load_slot("Carol", GAME, {"mode": 1}, set(ALL_LOCATIONS))

    assert result.problem is None and result.location_mismatch is False
    assert seen == [({GAME: {"mode": 1}}, {"mode": 1})]
    assert getattr(engine.world("Carol").multiworld, "generation_is_fake", None) is True
    assert engine.evaluate("Carol", [], ALL_LOCATIONS).stuck_count == 2


async def test_slot_data_preview_builds_a_separate_world_with_real_progress(engine, world_cls, monkeypatch):
    from multiverse_tracker.ap.logic import LogicService, PreviewProgress
    from multiverse_tracker.session.runner import LogicRunner

    live = engine.world("Alice")
    original = world_cls.set_rules

    def set_rules(world):
        original(world)
        if world.multiworld.re_gen_passthrough[GAME]["close_free_check"]:
            world.get_location("Free 2").access_rule = lambda _: False

    monkeypatch.setattr(world_cls, "ut_can_gen_without_yaml", True, raising=False)
    monkeypatch.setattr(world_cls, "set_rules", set_rules)
    runner = LogicRunner()
    items = [received("Cave Key")]
    checked = frozenset({loc_id(engine, "Free 1")})
    progress = PreviewProgress(items, checked, frozenset(ALL_LOCATIONS), len(ALL_LOCATIONS), {})
    try:
        service = LogicService(engine, runner)
        data = {"close_free_check": True}
        counts, note = await service.preview_slot_data("Alice", GAME, data, 1, 0, progress)
        assert counts == {"in_logic": 3, "glitched": 0, "excluded": 1} and "Unvalidated" in note
        incomplete = PreviewProgress(items, checked, None, 999, {})
        rejected, note = await service.preview_slot_data("Alice", GAME, data, 1, 0, incomplete)
        assert not rejected and "999" in note
    finally:
        await runner.close()
    assert engine.world("Alice") is live
    assert engine.evaluate("Alice", items, ALL_LOCATIONS - checked).in_logic_count == 4


async def test_slot_data_preview_explains_worlds_that_use_only_yaml(engine):
    from multiverse_tracker.ap.logic import LogicService, PreviewProgress
    from multiverse_tracker.session.runner import LogicRunner

    runner = LogicRunner()
    try:
        service = LogicService(engine, runner)
        progress = PreviewProgress([], frozenset(), frozenset(ALL_LOCATIONS), len(ALL_LOCATIONS), {})
        counts, note = await service.preview_slot_data("Alice", GAME, {"unused": 1}, 1, 0, progress)
        assert not counts and "didn't use slot data" in note
    finally:
        await runner.close()


def test_yamlless_world_regenerates_on_interpreted_data(world_cls, empty_players, monkeypatch):
    monkeypatch.setattr(world_cls, "ut_can_gen_without_yaml", True, raising=False)
    monkeypatch.setattr(
        world_cls,
        "interpret_slot_data",
        lambda self, slot_data: {"parsed": slot_data["mode"]},
        raising=False,
    )

    engine = LogicEngine(empty_players)
    assert engine.load_slot("Carol", GAME, {"mode": 1}, set(ALL_LOCATIONS)).problem is None
    assert getattr(engine.world("Carol").multiworld, "re_gen_passthrough", None) == {GAME: {"parsed": 1}}


@pytest.mark.parametrize("returned, expected", [({"parsed": 1}, {"parsed": 1}), (None, {"mode": 1})])
def test_yamlless_static_interpret_slot_data(world_cls, empty_players, monkeypatch, returned, expected):
    monkeypatch.setattr(world_cls, "ut_can_gen_without_yaml", True, raising=False)
    monkeypatch.setattr(
        world_cls,
        "interpret_slot_data",
        staticmethod(lambda slot_data: returned),
        raising=False,
    )

    engine = LogicEngine(empty_players)
    assert engine.load_slot("Carol", GAME, {"mode": 1}, set(ALL_LOCATIONS)).problem is None
    assert getattr(engine.world("Carol").multiworld, "re_gen_passthrough", None) == {GAME: expected}


def test_yamlless_slot_name_survives_generation_untouched(world_cls, empty_players, monkeypatch):
    monkeypatch.setattr(world_cls, "ut_can_gen_without_yaml", True, raising=False)
    name = "A {player} %%"
    engine = LogicEngine(empty_players)
    assert engine.load_slot(name, GAME, {}, set(ALL_LOCATIONS)).problem is None
    assert engine.world(name).multiworld.player_name[1] == name


def test_yamlless_slot_keeps_generic_options_from_its_yaml(world_cls, monkeypatch, activated):
    monkeypatch.setattr(world_cls, "ut_can_gen_without_yaml", True, raising=False)
    engine = LogicEngine(FIXTURES / "players")
    engine.prepare()
    assert "Alice" in engine.yaml_names()

    assert engine.load_slot("Alice", GAME, {}, set(ALL_LOCATIONS)).problem is None
    assert engine.world("Alice").options.non_local_items.value == {
        "Cave Key",
        "Left Half",
        "Right Half",
        "Lamp",
    }
    assert engine.load_slot("Dave", GAME, {}, set(ALL_LOCATIONS)).problem is None
    assert engine.world("Dave").options.non_local_items.value == set()


def test_interpret_slot_data_regen_uses_own_multiworld(engine, world_cls, monkeypatch):
    bob_before = engine.load_slot("Bob", GAME, {}, set(ALL_LOCATIONS))
    assert bob_before.problem is None
    shared = engine.world("Bob").multiworld
    assert engine.world("Bob").player == 2

    monkeypatch.setattr(
        world_cls,
        "interpret_slot_data",
        lambda self, slot_data: {"parsed": True},
        raising=False,
    )
    assert engine.load_slot("Bob", GAME, {"x": 1}, set(ALL_LOCATIONS)).problem is None

    bob = engine.world("Bob")
    assert bob.multiworld is not shared and bob.player == 1
    assert bob.multiworld.re_gen_passthrough == {GAME: {"parsed": True}}
    assert bob.options.non_local_items.value == {
        "Cave Key",
        "Left Half",
        "Right Half",
        "Lamp",
    }
    assert engine.evaluate("Bob", [received("Cave Key")], ALL_LOCATIONS).stuck_count == 5
    assert engine.evaluate("Alice", [], ALL_LOCATIONS).stuck_count == 2


def test_failing_interpret_slot_data_is_generation_failed(engine, world_cls, monkeypatch):
    def boom(self, slot_data):
        raise RuntimeError("slot data unreadable")

    monkeypatch.setattr(world_cls, "interpret_slot_data", boom, raising=False)
    result = engine.load_slot("Alice", GAME, {}, set(ALL_LOCATIONS))
    assert result.problem is LoadProblem.generation_failed
    assert "slot data unreadable" in result.message


def test_glitched_logic(engine, world_cls, monkeypatch):
    monkeypatch.setattr(world_cls, "glitches_item_name", "Lamp", raising=False)
    tower = loc_id(engine, "Tower 1")

    snap = engine.evaluate("Alice", [], ALL_LOCATIONS)
    assert names(snap, LocationGroup.glitched) == {"Tower 1"}
    assert snap.glitched_ids == {tower}
    assert tower not in snap.in_logic_ids
    assert snap.stuck_count == 2
    assert snap.go_mode is GoMode.glitched

    hinted = engine.evaluate("Alice", [], ALL_LOCATIONS, hinted={tower})
    assert names(hinted, LocationGroup.hinted_glitched) == {"Tower 1"}
    assert hinted.hinted_in_logic == 0

    ignored = engine.evaluate("Alice", [], ALL_LOCATIONS, ignored={tower})
    assert ignored.glitched_ids == frozenset()

    in_logic = engine.evaluate("Alice", [received("Lamp")], ALL_LOCATIONS)
    assert in_logic.glitched_ids == frozenset()
    assert "Tower 1" in names(in_logic, LocationGroup.default)


def test_excluded_glitched_group(engine, world_cls, monkeypatch):
    monkeypatch.setattr(world_cls, "glitches_item_name", "Cave Key", raising=False)
    monkeypatch.setattr(
        engine.world("Alice").get_location("Cave 1"),
        "progress_type",
        engine.world("Alice").get_location("Junk Spot").progress_type,
    )
    snap = engine.evaluate("Alice", [], ALL_LOCATIONS)
    assert names(snap, LocationGroup.excluded_glitched) == {"Cave 1"}


def test_unknown_glitches_item_is_not_fatal(engine, world_cls, monkeypatch):
    monkeypatch.setattr(world_cls, "glitches_item_name", "No Such Item", raising=False)
    assert engine.evaluate("Alice", [], ALL_LOCATIONS).glitched_ids == frozenset()


def test_go_mode(engine):
    assert engine.evaluate("Alice", [], ALL_LOCATIONS).go_mode is GoMode.no
    assert engine.evaluate("Alice", [received("Lamp")], ALL_LOCATIONS).go_mode is GoMode.yes


def test_entries_sorted_by_group_then_region_and_name(engine):
    snap = engine.evaluate(
        "Alice",
        [received("Cave Key")],
        ALL_LOCATIONS,
        hinted={loc_id(engine, "Free 2")},
    )
    assert [(e.group, e.name) for e in snap.entries] == [
        (LocationGroup.default, "Cave 1"),
        (LocationGroup.default, "Cave 2"),
        (LocationGroup.default, "Cave 3"),
        (LocationGroup.default, "Free 1"),
        (LocationGroup.hinted, "Free 2"),
        (LocationGroup.excluded, "Junk Spot"),
    ]


def test_location_group_sorts_in_declared_order():
    declared = [
        "default",
        "hinted",
        "excluded",
        "excluded_glitched",
        "hinted_glitched",
        "glitched",
        "unconnected",
        "out_of_logic",
        "excluded_out_of_logic",
    ]
    assert [g.value for g in sorted(LocationGroup)] == declared


def test_custom_ut_sort(engine, world_cls, monkeypatch):
    monkeypatch.setattr(
        world_cls,
        "custom_ut_sort",
        lambda self, region, location: -int(location.split()[-1]),
        raising=False,
    )
    snap = engine.evaluate(
        "Alice",
        [received("Cave Key")],
        ALL_LOCATIONS,
        ignored={loc_id(engine, "Junk Spot")},
    )
    assert [e.name for e in snap.entries] == [
        "Cave 3",
        "Free 2",
        "Cave 2",
        "Free 1",
        "Cave 1",
    ]


def test_broken_custom_ut_sort_falls_back(engine, world_cls, monkeypatch):
    def boom(self, region, location):
        raise ValueError("bad sort")

    monkeypatch.setattr(world_cls, "custom_ut_sort", boom, raising=False)
    snap = engine.evaluate("Alice", [], ALL_LOCATIONS)
    assert [e.name for e in snap.entries] == ["Free 1", "Free 2", "Junk Spot"]


def test_location_alias(engine, world_cls, monkeypatch):
    free = loc_id(engine, "Free 1")
    monkeypatch.setattr(world_cls, "location_id_to_alias", {free: "The Fridge"}, raising=False)
    snap = engine.evaluate("Alice", [], ALL_LOCATIONS)
    assert Entry(free, "Free 1 (The Fridge)", "Menu", LocationGroup.default) in snap.entries


def test_unconnected_entrances_and_found_entrances(engine, world_cls, monkeypatch):
    world = engine.world("Alice")
    hole = world.get_region("Menu").create_exit("Mystery Hole")

    snap = engine.evaluate("Alice", [], ALL_LOCATIONS)
    assert Entry(None, "Mystery Hole", "Menu", LocationGroup.unconnected) in snap.entries
    assert snap.stuck_count == 3

    calls = []

    def reconnect_found_entrances(self, key, value):
        calls.append((key, value))
        hole.connect(self.get_region("Cave"))

    monkeypatch.setattr(world_cls, "reconnect_found_entrances", reconnect_found_entrances, raising=False)
    engine.apply_found_entrances("Alice", "found_key", {"Mystery Hole": "Cave"})

    assert calls == [("found_key", {"Mystery Hole": "Cave"})]
    snap = engine.evaluate("Alice", [], ALL_LOCATIONS)
    assert names(snap, LocationGroup.unconnected) == set()
    assert "Cave 1" in names(snap)
    assert snap.stuck_count == 5


def test_apply_found_entrances_without_hook_is_a_no_op(engine):
    engine.apply_found_entrances("Alice", "found_key", {})


def test_progression_pool(engine):
    assert sorted(engine.progression_pool("Alice")) == sorted(
        (ITEM_IDS[n], n) for n in ("Cave Key", "Left Half", "Right Half", "Lamp")
    )


def test_count_with(engine):
    assert engine.count_with("Alice", [], ALL_LOCATIONS) == 2
    assert engine.count_with("Alice", [], ALL_LOCATIONS, count_excluded=True) == 3
    assert engine.count_with("Alice", [], ALL_LOCATIONS, extra_names=["Cave Key"]) == 5
    assert engine.count_with("Alice", [received("Left Half")], ALL_LOCATIONS, extra_names=["Right Half"]) == 6
    assert (
        engine.count_with(
            "Alice",
            [received("Left Half")],
            ALL_LOCATIONS,
            extra_names=["Right Half"],
            without_names=["Left Half"],
        )
        == 2
    )
    assert (
        engine.count_with(
            "Alice",
            [],
            ALL_LOCATIONS,
            extra_names=["Cave Key", "Lamp"],
            without_names=["Lamp"],
        )
        == 5
    )


def test_collection_state(engine):
    state = engine.collection_state("Alice", [received("Lamp")])
    world = engine.world("Alice")
    assert state.has("Lamp", world.player)
    assert state.has("Victory", world.player)  # events are swept in
    assert world.get_location("Tower 1").can_reach(state)


def test_item_location_is_attached_only_for_own_slot(activated):
    engine = LogicEngine(FIXTURES / "players")
    engine.load_slot("Alice", GAME, {}, set(ALL_LOCATIONS), slot_number=7)
    world = engine.world("Alice")
    collected = []
    original = world.collect

    def spy(state, item):
        collected.append(item.location.name if item.location else None)
        return original(state, item)

    world.collect = spy
    free = loc_id(engine, "Free 1")
    engine.evaluate(
        "Alice",
        [
            received("Rupee", free, 7),
            received("Rupee", free, 8),
            received("Rupee", -1, 0),
        ],
        ALL_LOCATIONS,
    )
    assert collected[:3] == ["Free 1", None, None]


def test_received_flags_make_an_item_progression(engine, world_cls):
    world = engine.world("Alice")
    assert world.create_item("Rupee").advancement is False
    state = engine.collection_state("Alice", [received("Rupee", flags=0b001)])
    assert state.prog_items[world.player]["Rupee"] == 1


def test_unknown_item_id_names_the_game(engine):
    with pytest.raises(EngineError, match=f"{GAME}.*12345"):
        engine.evaluate("Alice", [ReceivedItem(12345, -1, 0, 0)], ALL_LOCATIONS)


def test_nonpositive_item_ids_are_skipped(engine):
    assert engine.evaluate("Alice", [ReceivedItem(-2, -1, 0, 0)], ALL_LOCATIONS).stuck_count == 2


def test_unloaded_slot_raises_clearly(engine):
    for call in (
        lambda: engine.evaluate("Bob", [], ALL_LOCATIONS),
        lambda: engine.world("Bob"),
        lambda: engine.progression_pool("Bob"),
    ):
        with pytest.raises(EngineError, match="Bob"):
            call()


def test_no_yamls_is_recorded(empty_players, activated):
    engine = LogicEngine(empty_players)
    engine.prepare()
    assert engine.yaml_names() == []
    result = engine.load_slot("Alice", GAME, {}, set())
    assert result.problem is LoadProblem.no_yaml
    assert str(empty_players) in result.message


def test_missing_players_folder_is_recorded(tmp_path, activated):
    engine = LogicEngine(tmp_path / "nope")
    engine.prepare()
    assert engine.load_slot("Alice", GAME, {}, set()).problem is LoadProblem.no_yaml


def test_only_bad_yaml_is_recorded(empty_players, activated):
    (empty_players / "bad.yaml").write_text("name: [unclosed\n")
    engine = LogicEngine(empty_players)
    engine.prepare()
    assert engine.yaml_names() == []
    result = engine.load_slot("Alice", GAME, {}, set())
    assert result.problem is LoadProblem.generation_failed
    assert "bad.yaml" in result.message


def test_bad_yaml_does_not_take_good_slots_down(empty_players, activated):
    (empty_players / "alice.yaml").write_text((FIXTURES / "players" / "alice.yaml").read_text())
    (empty_players / "bad.yaml").write_text("name: [unclosed\n")
    (empty_players / "other.yaml").write_text("name: Eve\ngame: Broken Demo Quest\nBroken Demo Quest: {}\n")
    engine = LogicEngine(empty_players)
    engine.prepare()

    assert engine.yaml_names() == ["Alice"]
    assert engine.load_slot("Alice", GAME, {}, set(ALL_LOCATIONS)).problem is None
    assert engine.evaluate("Alice", [], ALL_LOCATIONS).stuck_count == 2

    result = engine.load_slot("Nobody", GAME, {}, set())
    assert result.problem is LoadProblem.generation_failed
    assert "bad.yaml" in result.message and "other.yaml" in result.message


def test_duplicate_names_across_files_can_be_assigned(empty_players, activated):
    (empty_players / "a.yaml").write_text((FIXTURES / "players" / "alice.yaml").read_text())
    text = (FIXTURES / "players" / "alice.yaml").read_text()
    (empty_players / "b.yaml").write_text(text.replace("MVT Test World:\n", "MVT Test World:\n  progression_balancing: 25\n"))
    engine = LogicEngine(empty_players)
    choices, matches = engine.yaml_catalog()
    assert choices == ["Alice (a.yaml)", "Alice (b.yaml)"] and matches == {"Alice"}
    result = engine.load_slot("Alice", GAME, {}, set())
    assert result.problem is LoadProblem.ambiguous_yaml
    assert "Assign YAML" in result.message
    assert engine.restore_assignments({"Alice": choices[1]}) == {}
    assert engine.yaml_path(choices[1]) == empty_players / "b.yaml"
    assert engine.load_slot("Alice", GAME, {}, None).problem is None
    chosen_options = engine.options_summary("Alice")
    engine.assign("Alice", choices[0])
    assert engine.load_slot("Alice", GAME, {}, None).problem is None
    assert engine.options_summary("Alice") != chosen_options


def test_meta_file_is_not_a_player(empty_players, activated):
    (empty_players / "alice.yaml").write_text((FIXTURES / "players" / "alice.yaml").read_text())
    (empty_players / "meta.yaml").write_text("meta_description: test\n")
    engine = LogicEngine(empty_players)
    assert engine.yaml_names() == ["Alice"]


def test_only_a_meta_file_counts_as_no_yamls(empty_players, activated):
    (empty_players / "meta.yaml").write_text("meta_description: test\n")
    result = LogicEngine(empty_players).load_slot("Alice", GAME, {}, set())
    assert result.problem is LoadProblem.no_yaml


def test_prepare_generates_once(engine, monkeypatch):
    import Generate

    def fail(*args, **kwargs):
        raise AssertionError("generated twice")

    monkeypatch.setattr(Generate, "main", fail)
    engine.prepare()
    assert engine.load_slot("Bob", GAME, {}, set(ALL_LOCATIONS)).problem is None


def test_sys_argv_is_left_alone(activated, monkeypatch):
    argv = ["pytest", "--not-a-generate-flag"]
    monkeypatch.setattr(sys, "argv", list(argv))
    LogicEngine(FIXTURES / "players").prepare()
    assert sys.argv == argv


def test_engine_refuses_to_start_before_activation(tmp_path):
    code = textwrap.dedent(f"""\
        import sys
        from multiverse_tracker.engine.logic import EngineError, LogicEngine
        assert "BaseClasses" not in sys.modules and "worlds" not in sys.modules
        try:
            LogicEngine({str(tmp_path)!r})
        except EngineError as e:
            assert "activate" in str(e), e
        else:
            raise SystemExit("LogicEngine started without activation")
        """)
    subprocess.run([sys.executable, "-c", code], check=True)


# Worlds that regenerate from slot data need what a real server would send, as in OSRS's fill_slot_data.
SMOKE_WORLDS = [
    ("hk", "Hollow Knight", {}),
    ("oot", "Ocarina of Time", {}),
    (
        "osrs",
        "Old School Runescape",
        {"brutal_grinds": 0, "starting_area": "Area: Lumbridge"},
    ),
]


@pytest.mark.integration
@pytest.mark.parametrize("folder, game, slot_data", SMOKE_WORLDS, ids=[w[0] for w in SMOKE_WORLDS])
def test_bundled_world_smoke(activated, empty_players, folder, game, slot_data):
    import worlds
    from worlds.AutoWorld import AutoWorldRegister

    if game not in AutoWorldRegister.world_types:
        reason = worlds.failed_world_loads.get(folder, "not registered").strip().splitlines()[-1]
        pytest.skip(f"{game} can't load here because of a missing dependency: {reason}")

    (empty_players / "player.yaml").write_text(f'name: Smoke\ngame: "{game}"\n"{game}": {{}}\n')
    engine = LogicEngine(empty_players)
    engine.prepare()
    assert engine.yaml_names() == ["Smoke"]

    first = engine.load_slot("Smoke", game, slot_data, set())
    assert first.problem is None, first.message
    world = engine.world("Smoke")
    locations = {loc.address for loc in world.get_locations() if isinstance(loc.address, int)}
    assert locations
    assert engine.load_slot("Smoke", game, slot_data, locations).location_mismatch is False

    snap = engine.evaluate("Smoke", [], locations)
    assert snap.entries and snap.in_logic_ids <= locations
    assert engine.progression_pool("Smoke")
    assert engine.count_with("Smoke", [], locations) == snap.stuck_count


def test_location_alias_keeps_the_real_name_for_commands(engine, world_cls, monkeypatch):
    free = loc_id(engine, "Free 1")
    monkeypatch.setattr(world_cls, "location_id_to_alias", {free: "The Fridge"}, raising=False)
    snap = engine.evaluate("Alice", [], ALL_LOCATIONS)
    entry = next(e for e in snap.entries if e.id == free)
    assert entry.name == "Free 1 (The Fridge)" and entry.base_name == "Free 1"
