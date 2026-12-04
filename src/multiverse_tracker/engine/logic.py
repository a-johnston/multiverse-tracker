"""What's in logic, for any number of slots in one process.

Ported from Universal Tracker's TrackerCore (TMain, run_generator, initalize_tracker_core,
regen_slots and the first half of updateTracker). See NOTICE. Upstream keeps one player's state and
class-level multiworld caches; here each LogicEngine owns its multiworlds and returns plain data.

Archipelago is imported lazily, so this module imports anywhere, but constructing a LogicEngine
before multiverse_tracker.ap.bootstrap.activate() raises EngineError.
"""

from __future__ import annotations

import inspect
import json
import logging
import re
import shutil
import sys
import tempfile
import zipfile
from collections import Counter
from collections.abc import Collection, Generator, Iterable, Iterator
from collections.abc import Set as AbstractSet
from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, cast

from multiverse_tracker.engine.snapshot import (
    Entry,
    GoMode,
    LocationGroup,
    ReceivedItem,
    Snapshot,
)

if TYPE_CHECKING:
    from argparse import Namespace

    from BaseClasses import CollectionState, Entrance, Location, MultiWorld
    from worlds.AutoWorld import World

logger = logging.getLogger(__name__)

# Upstream's "default" DeferredEntranceMode: worlds decide whether entrances start disconnected.
_ENFORCE_DEFERRED_CONNECTIONS = "default"
_ALLOW_PARTIAL_ENTRANCES = True

_GEN_STEPS = (
    "generate_early",
    "create_regions",
    "create_items",
    "set_rules",
    "connect_entrances",
    "generate_basic",
)


class _TrackerAttributes(Protocol):
    """Tracker extensions added to AP MultiWorlds for third-party worlds to inspect."""

    generation_is_fake: bool
    re_gen_passthrough: dict[str, Any]
    enforce_deferred_connections: str


class EngineError(Exception):
    """The engine was misused, or a world's data can't be reconciled with the server's."""


class LoadProblem(StrEnum):
    disabled = "disabled"
    no_world = "no_world"
    no_yaml = "no_yaml"
    ambiguous_yaml = "ambiguous_yaml"
    game_mismatch = "game_mismatch"
    generation_failed = "generation_failed"


@dataclass(frozen=True, slots=True)
class LoadResult:
    problem: LoadProblem | None
    message: str
    location_mismatch: bool
    used_slot_data: bool = False


class _LoadFailure(Exception):
    def __init__(self, problem: LoadProblem, message: str) -> None:
        super().__init__(message)
        self.problem = problem
        self.message = message


@dataclass(frozen=True, slots=True)
class _Slot:
    multiworld: MultiWorld
    player: int
    number: int | None  # the server's slot number, when the caller knows it

    @property
    def world(self) -> World:
        return self.multiworld.worlds[self.player]


@dataclass(frozen=True, slots=True)
class _YamlCandidate:
    slot: _Slot
    game: str
    path: Path
    files: tuple[Path, ...]  # The original generation batch, for slot-data regeneration.
    common_options: dict[str, Any]

    @property
    def name(self) -> str:
        return self.slot.multiworld.player_name[self.slot.player]


def _require_activated() -> None:
    utils = sys.modules.get("Utils")
    if not hasattr(getattr(utils, "user_path", None), "cached_path"):
        raise EngineError(
            "Archipelago isn't active: call multiverse_tracker.ap.bootstrap.activate(...) before creating a LogicEngine."
        )


class LogicEngine:
    """Generates worlds from the YAMLs in players_dir and evaluates logic for loaded slots.

    Holds no module or class-level state, so engines don't see each other's slots. Calls must still
    be serialized, across all engines in the process: generation reseeds the global `random` and
    worlds may touch process-global state. Run every call on one worker thread (Task 5 does).
    """

    def __init__(self, players_dir: Path | str) -> None:
        _require_activated()
        self._players_dir = Path(players_dir)
        self._prepared = False
        self._yaml_problems: list[str] = []
        self._slots: dict[str, _Slot] = {}
        self._assignments: dict[str, str] = {}
        self._yaml_candidates: dict[str, _YamlCandidate] = {}
        self._ambiguous_yaml_names: set[str] = set()

    # Generation

    def prepare(self) -> None:
        """Generate all YAMLs into one multiworld, once. Problems are recorded for load_slot to report.

        Generate fails as a whole on one bad file, and a shared players folder is likely to hold a YAML
        for a world someone hasn't installed. So on failure each file is tried alone and the good ones
        are generated together, which keeps every other slot tracking.
        """
        if self._prepared:
            return
        self._prepared = True
        files = tuple(self._player_files())
        if not files:
            return
        candidates = self._generate_candidates(files)
        counts = Counter(candidate.name for candidate in candidates)
        self._ambiguous_yaml_names = {name for name, count in counts.items() if count > 1}
        used = set(counts)
        for candidate in candidates:
            name = candidate.name
            if name in self._ambiguous_yaml_names:
                label = f"{name} ({candidate.path.name})"
                name = label
                suffix = 1
                while name in used:
                    suffix += 1
                    name = f"{label} #{suffix}"
                used.add(name)
            self._yaml_candidates[name] = candidate

    def _generate_candidates(self, files: tuple[Path, ...]) -> list[_YamlCandidate]:
        try:
            return self._generate_launch(files)
        except Exception:
            logger.warning("Generating all YAMLs in %s failed; trying each alone", self._players_dir, exc_info=True)

        good = []
        candidates = []
        for file in files:
            try:
                candidates.extend(self._generate_launch((file,)))
                good.append(file)
            except Exception as e:
                logger.warning("YAML %s can't be generated", file, exc_info=True)
                self._yaml_problems.append(f"{file.name}: {_describe(e)}")
        if 1 < len(good) < len(files):
            try:
                return self._generate_launch(tuple(good))
            except Exception:
                logger.warning("Generating the remaining YAMLs failed; keeping separate worlds", exc_info=True)
        return candidates

    def yaml_names(self) -> list[str]:
        self.prepare()
        return list(self._yaml_candidates)

    def yaml_catalog(self) -> tuple[list[str], set[str]]:
        """Assignment choices, and literal slot names (including those requiring a choice)."""
        choices = self.yaml_names()
        return choices, {candidate.name for candidate in self._yaml_candidates.values()}

    def yaml_path(self, name: str) -> Path | None:
        self.prepare()
        candidate = self._yaml_candidates.get(name)
        return candidate.path if candidate else None

    def assign(self, slot_name: str, yaml_name: str) -> None:
        if slot_name == yaml_name:
            self._assignments.pop(slot_name, None)
        elif yaml_name not in self.yaml_names():
            raise EngineError(f"Unknown YAML: {yaml_name}")
        else:
            self._assignments[slot_name] = yaml_name

    def restore_assignments(self, assignments: dict[str, str]) -> dict[str, str]:
        """Replace seed-scoped assignments; return unavailable YAML mappings without raising."""
        names = set(self.yaml_names())
        invalid = {slot: name for slot, name in assignments.items() if name not in names}
        self._assignments = {slot: name for slot, name in assignments.items() if name in names and slot != name}
        return invalid

    def location_ids(self, slot_name: str) -> frozenset[int]:
        slot = self._slot(slot_name)
        return frozenset(loc.address for loc in slot.multiworld.get_locations(slot.player) if isinstance(loc.address, int))

    def options_summary(self, slot_name: str) -> str:
        world = self.world(slot_name)
        lines = []
        for name in world.options_dataclass.type_hints:
            option = getattr(world.options, name)
            try:
                value = option.current_option_name
            except (AttributeError, KeyError, TypeError, ValueError):
                # Tracker hooks can leave plain values, or values a custom option can't name.
                value = getattr(option, "value", option)
            lines.append(f"{name}: {value}")
        return "\n".join(lines)

    def _player_files(self) -> list[Path]:
        """The files Generate would read as players, leaving out its meta and weights files."""
        if not self._players_dir.is_dir():
            return []
        support = self._support_file_names()
        return sorted(
            (
                p
                for p in self._players_dir.iterdir()
                if p.is_file() and not p.name.startswith(".") and not p.name.lower().endswith(".ini") and p.name not in support
            ),
            key=lambda p: p.name.casefold(),
        )

    @staticmethod
    def _support_file_names() -> set[str]:
        from settings import get_settings

        defaults = get_settings().generator
        return {
            Path(defaults.weights_file_path).name,
            Path(defaults.meta_file_path).name,
        }

    @contextmanager
    def _staged_yamls(self, files: Iterable[Path]) -> Generator[Path]:
        """A temporary players folder with just these files, plus any meta and weights files."""
        with tempfile.TemporaryDirectory(prefix="mvt-yamls-") as tmp:
            for file in files:
                shutil.copy(file, tmp)
            for name in self._support_file_names():
                if (self._players_dir / name).is_file():
                    shutil.copy(self._players_dir / name, tmp)
            yield Path(tmp)

    def _generate_launch(self, files: tuple[Path, ...]) -> list[_YamlCandidate]:
        with self._staged_yamls(files) as yaml_dir:
            args, seed = _roll(yaml_dir)
        from Generate import read_weights_yamls

        # Mirror how Generate numbers players: files in casefold order (as _player_files lists them),
        # empty documents skipped, and each document repeated `quantity` times.
        paths = [
            file
            for file in files
            for doc in read_weights_yamls(str(file))
            if doc is not None
            for _ in range(int(doc.get("quantity", 1)))
        ]
        games = args.game
        # Worlds that regenerate from slot data on connect don't need generating now.
        args.game = {slot: "Archipelago" if _can_gen_without_yaml(game) else game for slot, game in games.items()}
        common_options = self._stash_generic_options(args)
        multiworld = _build_multiworld(args, seed)
        return [
            _YamlCandidate(_Slot(multiworld, player, None), games[player], path, files, common_options.get(player, {}))
            for player, path in zip(sorted(args.name), paths, strict=True)
        ]

    def _stash_generic_options(self, args: Namespace) -> dict[int, dict[str, Any]]:
        """Keep the common options of slots swapped to the generic world, for their regeneration later."""
        from Options import PerGameCommonOptions

        common_options = {}
        for slot, game in args.game.items():
            if game != "Archipelago":
                continue
            common_options[slot] = {
                option_name: getattr(args, option_name)[slot] for option_name in PerGameCommonOptions.type_hints
            }
            for option_name, option_class in PerGameCommonOptions.type_hints.items():
                getattr(args, option_name)[slot] = option_class.from_any(option_class.default)
        return common_options

    def _generate_single(
        self,
        yaml_dir: Path,
        player: int,
        slot_name: str,
        game: str,
        passthrough: dict[str, Any],
    ) -> MultiWorld:
        """Generate one slot alone as player 1, passing slot data through to the world.

        player is the slot's position in yaml_dir. The name comes from the caller because a rolled
        name can differ from the server's: Generate reformats, trims and may randomize names.
        """
        args, seed = _roll(yaml_dir)
        args.multi = 1
        args.game = {1: game}
        args.player_ids = {1}
        candidate = self._yaml_candidates.get(self._assignments.get(slot_name, slot_name))
        _move_to_player_one(args, player, candidate.common_options if candidate else {})
        args.name = {1: slot_name}
        return _build_multiworld(args, seed, passthrough)

    # Loading

    def fork(self) -> LogicEngine:
        """A scratch engine with the same source YAMLs and assignments, but no shared world instances."""
        engine = LogicEngine(self._players_dir)
        engine._assignments = self._assignments.copy()
        return engine

    def load_slot(
        self,
        slot_name: str,
        game: str,
        slot_data: dict[str, Any],
        server_locations: AbstractSet[int] | None,
        *,
        slot_number: int | None = None,
    ) -> LoadResult:
        """Make a slot ready to evaluate, replacing any earlier load of it.

        server_locations is every location the server has for the slot, checked or not.
        slot_number is the server's number for this slot. It lets a world see which of its own
        locations an item came from, as upstream does; without it, items carry no location.
        """
        from worlds.AutoWorld import AutoWorldRegister

        self._slots.pop(slot_name, None)
        world_class = AutoWorldRegister.world_types.get(game)
        try:
            if world_class is None:
                raise _LoadFailure(LoadProblem.no_world, _missing_world_message(game))
            if getattr(world_class, "disable_ut", False):
                raise _LoadFailure(
                    LoadProblem.disabled,
                    f"The author of {game} has asked trackers not to compute its logic.",
                )
            self.prepare()
            yaml_name = self._assignments.get(slot_name)
            if yaml_name is None and slot_name in self._ambiguous_yaml_names:
                raise _LoadFailure(
                    LoadProblem.ambiguous_yaml,
                    f"Multiple YAMLs match {slot_name}. Right-click its row in Players and choose Assign YAML.",
                )
            candidate = self._yaml_candidates.get(yaml_name or slot_name)
            if yaml_name is None and candidate and candidate.name != slot_name:
                candidate = None  # Display labels of duplicate entries are not automatic matches.
            if yaml_name is not None and (candidate is None or candidate.game != game):
                raise _LoadFailure(LoadProblem.game_mismatch, f"The YAML for {yaml_name} is not for {game}.")
            if _can_gen_without_yaml(game):
                multiworld, player = self._load_without_yaml(world_class, slot_name, game, slot_data), 1
                used_slot_data = True
            else:
                multiworld, player, used_slot_data = self._load_from_yaml(candidate, slot_name, game, slot_data)
        except _LoadFailure as e:
            return LoadResult(e.problem, e.message, False)
        except Exception as e:
            logger.exception("Generating %s (%s) failed", slot_name, game)
            return LoadResult(
                LoadProblem.generation_failed,
                f"Generating {slot_name} ({game}) failed: {_describe(e)}",
                False,
            )

        self._slots[slot_name] = _Slot(multiworld, player, slot_number)
        local_locations = {location.address for location in multiworld.get_locations(player) if isinstance(location.address, int)}
        mismatch = server_locations is not None and local_locations != set(server_locations)
        message = ""
        if mismatch and server_locations is not None:
            message = (
                f"The generated world for {slot_name} ({game}) has {len(local_locations)} locations but the "
                f"server has {len(server_locations)}. Logic may be wrong; check for random options in the YAML."
            )
            logger.warning(message)
        return LoadResult(None, message, mismatch, used_slot_data)

    def _load_without_yaml(self, world_class: type[World], slot_name: str, game: str, slot_data: Any) -> MultiWorld:
        with tempfile.TemporaryDirectory(prefix="mvt-yamlless-") as tmp:
            yaml_dir = Path(tmp)
            (yaml_dir / "yamlless_yaml.yaml").write_text(
                json.dumps({"name": slot_name, "game": game, game: {}}),
                encoding="utf-8",
            )
            hook = inspect.getattr_static(world_class, "interpret_slot_data", None)
            if isinstance(hook, (staticmethod, classmethod)):
                # No instance needed. Upstream fails here when this returns nothing; slot data still works.
                interpreted = _interpret_slot_data(world_class, slot_data)
                return self._generate_single(yaml_dir, 1, slot_name, game, {game: interpreted or slot_data})
            multiworld = self._generate_single(yaml_dir, 1, slot_name, game, {game: slot_data})
            interpreted = _interpret_slot_data(multiworld.worlds[1], slot_data)
            if interpreted:
                return self._generate_single(yaml_dir, 1, slot_name, game, {game: interpreted})
            return multiworld

    def _load_from_yaml(
        self, candidate: _YamlCandidate | None, slot_name: str, game: str, slot_data: Any
    ) -> tuple[MultiWorld, int, bool]:
        if candidate is None:
            raise self._no_slot_failure(slot_name)
        launch, player = candidate.slot.multiworld, candidate.slot.player
        local_game = candidate.slot.world.game
        if local_game != game:
            raise _LoadFailure(
                LoadProblem.game_mismatch,
                f"The server says {slot_name} plays {game}, but their YAML in {self._players_dir} is for {local_game}.",
            )
        interpreted = _interpret_slot_data(launch.worlds[player], slot_data)
        if interpreted:
            with self._staged_yamls(candidate.files) as yaml_dir:
                return self._generate_single(yaml_dir, player, slot_name, game, {game: interpreted}), 1, True
        return launch, player, False

    def _no_slot_failure(self, slot_name: str) -> _LoadFailure:
        if self._yaml_problems:
            problems = "\n".join(self._yaml_problems)
            return _LoadFailure(
                LoadProblem.generation_failed,
                f"No generated world for {slot_name}, and some YAMLs in {self._players_dir} failed:\n{problems}",
            )
        known = ", ".join(self.yaml_names()) or "none"
        return _LoadFailure(
            LoadProblem.no_yaml,
            f"No YAML for {slot_name} in {self._players_dir}. Known players: {known}.",
        )

    # Evaluation

    def evaluate(
        self,
        slot_name: str,
        items: Iterable[ReceivedItem],
        missing: AbstractSet[int],
        ignored: Collection[int] = frozenset(),
        manual: Iterable[str] = (),
        hinted: Collection[int] = frozenset(),
        count_excluded: bool = False,
    ) -> Snapshot:
        """What's in logic for these items. Stuck count ignores `ignored` and `manual`, so players can't sway it."""
        from BaseClasses import LocationProgressType

        slot = self._slot(slot_name)
        items = list(items)
        manual = list(manual)
        base_state = self._state(slot, items)
        state = self._state(slot, items, manual) if manual else base_state
        glitches_state = self._glitches_state(slot, state)
        aliases = getattr(slot.world, "location_id_to_alias", {})

        def entries_from(
            locations: Iterable[Location],
            plain: LocationGroup,
            excluded: LocationGroup,
            hint: LocationGroup | None = None,
        ) -> Iterator[Entry]:
            for location in locations:
                if location.progress_type == LocationProgressType.EXCLUDED:
                    group = excluded
                elif hint is not None and location.address in hinted:
                    group = hint
                else:
                    group = plain
                name = location.name
                if location.address in aliases:
                    name += f" ({aliases[location.address]})"
                region = location.parent_region.name if location.parent_region else ""
                yield Entry(location.address, name, region, group, location.name)

        in_logic = _reachable_missing(slot, state, missing, skip=ignored)
        in_logic_ids = frozenset(location.address for location in in_logic if location.address is not None)
        glitched = []
        if glitches_state is not None:
            glitched = _reachable_missing(slot, glitches_state, missing, skip=in_logic_ids.union(ignored))

        glitched_ids = frozenset(location.address for location in glitched if location.address is not None)
        outside = (
            location
            for location in slot.multiworld.get_locations(slot.player)
            if isinstance(location.address, int)
            and location.address in missing
            and location.address not in ignored
            and location.address not in in_logic_ids
            and location.address not in glitched_ids
        )
        entries = [
            *entries_from(
                in_logic,
                LocationGroup.default,
                LocationGroup.excluded,
                LocationGroup.hinted,
            ),
            *entries_from(
                glitched,
                LocationGroup.glitched,
                LocationGroup.excluded_glitched,
                LocationGroup.hinted_glitched,
            ),
            *(
                Entry(
                    None,
                    entrance.name,
                    entrance.parent_region.name if entrance.parent_region else "",
                    LocationGroup.unconnected,
                )
                for entrance in _unconnected_entrances(slot, state)
            ),
        ]

        if slot.multiworld.has_beaten_game(state, slot.player):
            go_mode = GoMode.yes
        elif glitches_state is not None and slot.multiworld.has_beaten_game(glitches_state, slot.player):
            go_mode = GoMode.glitched
        else:
            go_mode = GoMode.no

        return Snapshot(
            entries=_sorted_entries(slot.world, entries),
            in_logic_ids=in_logic_ids,
            glitched_ids=glitched_ids,
            hinted_in_logic=sum(entry.group is LocationGroup.hinted for entry in entries),
            go_mode=go_mode,
            stuck_count=_stuck_count(slot, base_state, missing, count_excluded),
            out_of_logic=_sorted_entries(
                slot.world,
                list(entries_from(outside, LocationGroup.out_of_logic, LocationGroup.excluded_out_of_logic)),
            ),
            ignored_count=sum(location in missing for location in ignored),
        )

    def progression_pool(self, slot_name: str) -> list[tuple[int, str]]:
        """Id and name of every progression item copy in this slot's pool."""
        slot = self._slot(slot_name)
        return [
            (item.code, item.name)
            for item in slot.multiworld.itempool
            if item.player == slot.player and item.advancement and item.code is not None
        ]

    def count_with(
        self,
        slot_name: str,
        items: Iterable[ReceivedItem],
        missing: AbstractSet[int],
        extra_names: Iterable[str] = (),
        without_names: Iterable[str] = (),
        count_excluded: bool = False,
    ) -> int:
        """Stuck count as if extra_names had been received. without_names removes every copy of an item,
        received or extra, and wins over extra_names."""
        slot = self._slot(slot_name)
        without = set(without_names)
        id_to_name = slot.world.item_id_to_name
        kept = [item for item in items if id_to_name.get(item.item) not in without]
        extras = [name for name in extra_names if name not in without]
        return _stuck_count(slot, self._state(slot, kept, extras), missing, count_excluded)

    def apply_found_entrances(self, slot_name: str, key: str, value: Any) -> None:
        """Pass a data storage update for one of the world's found_entrances_datastorage_key to the world."""
        hook = getattr(self._slot(slot_name).world, "reconnect_found_entrances", None)
        if callable(hook):
            hook(key, value)

    def world(self, slot_name: str) -> World:
        return self._slot(slot_name).world

    def collection_state(self, slot_name: str, items: Iterable[ReceivedItem]) -> CollectionState:
        slot = self._slot(slot_name)
        return self._state(slot, list(items))

    def _slot(self, slot_name: str) -> _Slot:
        slot = self._slots.get(slot_name)
        if slot is None:
            raise EngineError(f"Slot {slot_name} isn't loaded. Call load_slot first and check its result.")
        return slot

    def _state(
        self,
        slot: _Slot,
        items: Iterable[ReceivedItem],
        extra_names: Iterable[str] = (),
    ) -> CollectionState:
        """A fresh state holding these items, with the slot's events swept in."""
        from BaseClasses import CollectionState, ItemClassification

        world = slot.world
        id_to_name = world.item_id_to_name
        items = [item for item in items if item.item > 0]
        unknown = sorted({item.item for item in items if item.item not in id_to_name})
        if unknown:
            raise EngineError(
                f"The installed {world.game} world doesn't know item ids {unknown} that the server sent. "
                "It's probably a different version from the one that generated this game."
            )

        state = CollectionState(slot.multiworld, _ALLOW_PARTIAL_ENTRANCES)
        for item in items:
            _collect(
                slot,
                state,
                id_to_name[item.item],
                item.flags,
                _source_location(slot, item),
            )
        for name in extra_names:
            _collect(slot, state, name, ItemClassification.progression, None)
        _sweep_events(slot, state)
        return state

    @staticmethod
    def _glitches_state(slot: _Slot, state: CollectionState) -> CollectionState | None:
        name = getattr(slot.world, "glitches_item_name", "")
        if not name:
            return None
        glitches_state = state.copy()
        if not _collect(slot, glitches_state, name, 0, None):
            return None
        _sweep_events(slot, glitches_state)
        return glitches_state


def _roll(yaml_dir: Path) -> tuple[Namespace, int]:
    """Read and roll a players folder. Passing argv leaves sys.argv and our own flags out of it."""
    from Generate import main, mystery_argparse

    args = mystery_argparse(["--player_files_path", str(yaml_dir), "--skip_output"])
    args.multi = 0  # player count comes from the files, whatever host.yaml says
    return main(args)


def _can_gen_without_yaml(game: str) -> bool:
    from worlds.AutoWorld import AutoWorldRegister

    return bool(getattr(AutoWorldRegister.world_types.get(game), "ut_can_gen_without_yaml", False))


def _move_to_player_one(args: Namespace, player: int, common_options: dict[str, Any]) -> None:
    """Copy one player's rolled options into slot 1, then restore any stashed common options."""
    if player != 1:
        for option_name, value in list(vars(args).items()):
            if isinstance(value, dict) and player in value:
                setattr(args, option_name, {1: value[player]})
    for option_name, value in common_options.items():
        setattr(args, option_name, {1: value})


def _build_multiworld(args: Namespace, seed: int, re_gen_passthrough: dict[str, Any] | None = None) -> MultiWorld:
    """Upstream's TMain: Main.main's world steps, without fill or output."""
    from BaseClasses import CollectionState, MultiWorld
    from worlds import AutoWorld
    from worlds.generic.Rules import exclusion_rules

    multiworld = MultiWorld(args.multi)
    # Tracker extensions are discovered dynamically by third-party worlds, not declared by AP.
    tracker = cast(_TrackerAttributes, multiworld)
    tracker.generation_is_fake = True
    if re_gen_passthrough is not None:
        tracker.re_gen_passthrough = re_gen_passthrough
    tracker.enforce_deferred_connections = _ENFORCE_DEFERRED_CONNECTIONS

    multiworld.set_seed(seed, args.race, str(args.outputname) if args.outputname else None)
    multiworld.plando_options = args.plando
    multiworld.game = args.game.copy()
    multiworld.player_name = args.name.copy()
    multiworld.set_options(args)
    multiworld.state = CollectionState(multiworld, _ALLOW_PARTIAL_ENTRANCES)

    for step in _GEN_STEPS:
        AutoWorld.call_all(multiworld, step)
        if step == "set_rules":
            for player in multiworld.player_ids:
                exclusion_rules(
                    multiworld,
                    player,
                    multiworld.worlds[player].options.exclude_locations.value,
                )

    # The server sends start inventory as received items; keep only events, or it would count twice.
    multiworld.precollected_items = {
        player: [item for item in items if item.code is None] for player, items in multiworld.precollected_items.items()
    }
    return multiworld


def _interpret_slot_data(world: World | type[World], slot_data: Any) -> Any:
    hook = getattr(world, "interpret_slot_data", None)
    return hook(slot_data) if callable(hook) else None


def _source_location(slot: _Slot, item: ReceivedItem) -> Location | None:
    """The slot's own location this item came from, if any."""
    if slot.number is None or item.player != slot.number or item.location <= 0:
        return None
    name = slot.world.location_id_to_name.get(item.location)
    return slot.multiworld.regions.location_cache[slot.player].get(name)


def _collect(
    slot: _Slot,
    state: CollectionState,
    name: str,
    flags: int,
    location: Location | None,
) -> bool:
    """Collect one item into state. A world that can't create it loses that item, not the whole evaluation."""
    try:
        item = slot.multiworld.create_item(name, slot.player)
    except Exception:
        logger.exception("%s couldn't create item %r", slot.world.game, name)
        return False
    item.location = location
    item.classification = item.classification | flags
    state.collect(item, True)
    return True


def _sweep_events(slot: _Slot, state: CollectionState) -> None:
    state.sweep_for_advancements(
        locations=[location for location in slot.multiworld.get_locations(slot.player) if not location.address]
    )


def _reachable_missing(
    slot: _Slot,
    state: CollectionState,
    missing: AbstractSet[int],
    skip: Collection[int] = frozenset(),
) -> list[Location]:
    return [
        location
        for location in slot.multiworld.get_reachable_locations(state, slot.player)
        if isinstance(location.address, int) and location.address in missing and location.address not in skip
    ]


def _unconnected_entrances(slot: _Slot, state: CollectionState) -> list[Entrance]:
    state.update_reachable_regions(slot.player)
    return [
        entrance
        for region in state.reachable_regions[slot.player]
        for entrance in region.exits
        if entrance.connected_region is None and entrance.can_reach(state)
    ]


def _stuck_count(slot: _Slot, state: CollectionState, missing: AbstractSet[int], count_excluded: bool) -> int:
    from BaseClasses import LocationProgressType

    locations = sum(
        count_excluded or location.progress_type != LocationProgressType.EXCLUDED
        for location in _reachable_missing(slot, state, missing)
    )
    return locations + len(_unconnected_entrances(slot, state))


def _sorted_entries(world: World, entries: list[Entry]) -> tuple[Entry, ...]:
    """Group order first. Within a group, the world's custom_ut_sort if it has one that works."""
    custom = getattr(world, "custom_ut_sort", None)

    def in_group_sorted(group_entries: list[Entry]) -> list[Entry]:
        if group_entries and callable(custom):
            try:
                return sorted(group_entries, key=lambda entry: custom(entry.region, entry.name))
            except Exception:
                logger.exception("%s's custom_ut_sort failed; sorting by region and name", world.game)
        return sorted(group_entries, key=lambda entry: (entry.region, entry.name))

    return tuple(entry for group in LocationGroup for entry in in_group_sorted([e for e in entries if e.group is group]))


def _describe(error: BaseException) -> str:
    text = str(error).strip()
    return f"{type(error).__name__}: {text}" if text else type(error).__name__


def _missing_world_message(game: str) -> str:
    from Utils import user_path

    failed = _find_failed_world(game)
    if failed is not None:
        key, reason = failed
        return f"The apworld '{key}' for {game} failed to load: {_failure_summary(reason)}."
    install = Path(user_path())
    return f"The world for {game} isn't installed. Put its .apworld file in {install / 'worlds'} or {install / 'custom_worlds'}."


def _failure_summary(reason: str) -> str:
    lines = [line.strip() for line in reason.splitlines() if line.strip()]
    last = lines[-1].rstrip(".") if lines else "no reason was recorded"
    missing = re.search(r"No module named '([^']+)'", last)
    if missing and not missing[1].startswith("worlds."):
        package = missing[1].split(".")[0]
        return (
            f"it needs the Python package '{package}', which is missing. "
            f"To add it, run: uv tool install --force --with {package} <path to multiverse-tracker>"
        )
    return last


def _find_failed_world(game: str) -> tuple[str, str] | None:
    """The entry of worlds.failed_world_loads most likely to be this game's world.

    Entries are keyed by file or folder name, or sometimes by game, and those names are often
    abbreviations. Prefer what the world says about itself, then fall back to comparing names.
    """
    import worlds

    failures: dict[str, str] | list[str] = worlds.failed_world_loads
    if isinstance(failures, list):  # AP 0.6.7 keeps names only; the reasons are logged.
        failures = dict.fromkeys(failures, "See the session log for the Archipelago error")
    if game in failures:
        return game, failures[game]
    for key, reason in failures.items():
        if _declared_game(key) == game:
            return key, reason
    for key, reason in failures.items():
        if _names_match(key, game):
            return key, reason
    return None


def _names_match(key: str, game: str) -> bool:
    compact = re.sub(r"[^a-z0-9]", "", key.lower())
    target = re.sub(r"[^a-z0-9]", "", game.lower())
    if compact == target:
        return True
    initials = "".join(word[0] for word in re.findall(r"[a-z0-9]+", game.lower()))
    if compact == initials:
        return True
    return len(compact) >= 4 and (compact in target or target in compact)


def _declared_game(key: str) -> str | None:
    """The game a failed world's source declares, from its manifest or else its World class."""
    import worlds

    source = next((s for s in worlds.world_sources if Path(s.path).stem == key), None)
    if source is None:
        return None

    def read(relative: str) -> str:
        if source.is_zip:
            with zipfile.ZipFile(source.resolved_path) as archive:
                return archive.read(f"{key}/{relative}").decode("utf-8")
        return Path(source.resolved_path, relative).read_text("utf-8")

    try:
        declared = json.loads(read("archipelago.json")).get("game")
        if declared:
            return declared
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        pass
    try:
        found = re.search(
            r"""^\s+game\s*(?::[^=\n]+)?=\s*["']([^"'\n]+)["']""",
            read("__init__.py"),
            re.MULTILINE,
        )
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return None
    return found[1] if found else None
