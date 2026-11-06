# Task 4 report: logic engine

Status: DONE_WITH_CONCERNS. Commit: `d45e110 feat: add logic engine ported from Universal Tracker` on `build/initial`.

## What was implemented

- `engine/snapshot.py`: `LocationGroup` (sorts in declared order, not alphabetically), `Entry`, `GoMode`, `Snapshot`, `ReceivedItem`. No Archipelago imports.
- `engine/logic.py`: `LoadProblem`, `LoadResult`, `LogicEngine` with every method in the brief, plus `EngineError`.
- Ported: `TMain`, `run_generator` (with `move_slots` and `stash_generic_options`), `initalize_tracker_core`, `regen_slots`, first half of `updateTracker`. Covers `generation_is_fake`, `re_gen_passthrough`, `enforce_deferred_connections`, `interpret_slot_data`, `ut_can_gen_without_yaml`, `disable_ut`, `glitches_item_name`, `location_id_to_alias`, `custom_ut_sort`, `reconnect_found_entrances`. The two reachable-location loops are merged.
- Fixed on the way: no `raise "string"`, no `sys.argv` mutation (`mystery_argparse` gets `argv`), no unbound `region`, no markup strings, no multiworld caches.
- Activation choice: Archipelago is imported lazily, so the module imports anywhere. `LogicEngine()` raises `EngineError` naming `activate` if Archipelago isn't active. A subprocess test covers this.
- Serialization requirement is documented on the class: all calls in the process go on one worker thread.
- `no_world` messages: looks through `worlds.failed_world_loads` by exact key, then the game the source declares (`archipelago.json`, or the `game =` line), then name comparison (compact, initials, containment of 4+ chars). Real output here:
  - `The apworld 'soe' for Secret of Evermore failed to load: it needs the Python package 'pyevermizer', which is missing.`
  - `The world for Totally Unknown isn't installed. Put its .apworld file in <data>/worlds.`
- `NOTICE`: added upstream's copyright lines and the MIT permission text.
- `pyproject.toml`: reworded the `integration` marker to include real worlds.
- New fixture `tests/fixtures/worlds/mvt_brk`: a third-party style apworld with a missing dependency, so `test_failed_apworld_is_named` runs against a real load failure. Its folder name doesn't resemble its game, so only the manifest can match it.

## Test results

`uv run pytest`: 112 passed, 1 skipped. Integration only: hk and oot pass, osrs skips.

Skip reason: `Old School Runescape can't load here because of a missing dependency: ModuleNotFoundError: No module named 'requests'`

## TDD evidence

RED, written before any engine code:

```
$ uv run pytest tests/test_engine.py -q
tests/test_engine.py:10: in <module>
    from multiverse_tracker.engine.logic import EngineError, LoadProblem, LogicEngine
E   ModuleNotFoundError: No module named 'multiverse_tracker.engine'
1 error in 0.09s
```

This RED is a collection error only, so it doesn't show individual tests can fail. To cover that, I ran mutations after GREEN; each failed exactly the expected test and was reverted:

| Mutation | Result |
|---|---|
| stuck count uses the manual state | `test_stuck_count_ignores_ignored_and_manual` failed |
| item location attached regardless of slot | `test_item_location_is_attached_only_for_own_slot` failed |
| `generation_is_fake` not set | `test_yamlless_world` failed |
| declared-game lookup disabled | `test_failed_apworld_is_named` failed |

GREEN:

```
$ uv run pytest -q --no-header --tb=short -W ignore -rs
SKIPPED [1] tests/test_engine.py:600: Old School Runescape can't load here because of a missing dependency: ModuleNotFoundError: No module named 'requests'
112 passed, 1 skipped in 3.24s
```

## Files changed

- `/Users/adam/code/multiverse-tracker/NOTICE`
- `/Users/adam/code/multiverse-tracker/pyproject.toml`
- `/Users/adam/code/multiverse-tracker/src/multiverse_tracker/engine/__init__.py`
- `/Users/adam/code/multiverse-tracker/src/multiverse_tracker/engine/logic.py`
- `/Users/adam/code/multiverse-tracker/src/multiverse_tracker/engine/snapshot.py`
- `/Users/adam/code/multiverse-tracker/tests/test_engine.py`
- `/Users/adam/code/multiverse-tracker/tests/fixtures/worlds/mvt_brk/__init__.py`
- `/Users/adam/code/multiverse-tracker/tests/fixtures/worlds/mvt_brk/archipelago.json`

## Self-review findings

Fixed during review:
- Looking up a regenerated slot by its rolled name could fail, because Generate trims and reformats names. Now it uses the player position and sets the name from the caller.
- Upstream's classmethod `interpret_slot_data` only works by accident (`callable(classmethod)` is false), and a static hook returning nothing fails generation. Both now generate from the interpreted data, or the slot data if there is none.
- Lines over 120 characters, and an activation check that could raise `AttributeError` on an unrelated `Utils` module.

Not separately verified by a test: the source-scan fallback for a world with no manifest, and `_load_from_yaml` with a world that returns falsy after mutating itself.

## Concerns

Decisions later tasks should know about:

1. **One additive interface change.** `load_slot` gains an optional keyword `slot_number: int | None = None`. Upstream attaches an item's source location only when the finder is this slot, and the brief's signature has no server slot number. Without it, items carry no location rather than a guessed one. Task 5 should pass it; it already has `slot`.
2. **`prepare()` goes further than upstream on bad YAMLs.** Upstream's one bad file stops everything, and a shared folder could hold a YAML for a world someone hasn't installed. On failure, each file is tried alone and the good ones are generated together. Any slot not generated gets `generation_failed` listing the bad files, rather than `no_yaml`. This costs up to n+1 generations, on the failure path only.
3. **`without_names` removes every copy of an item, received or extra, and wins over `extra_names`.** The brief doesn't define this. It matches the Task 11 examples in the plan as I checked them by hand, but Task 11 isn't built, and a partly collected multi-copy item will show higher necessity than removing one copy would.
4. **Behaviours chosen where upstream or the brief left room:**
   - An unknown received item id raises `EngineError` from `evaluate`, `count_with` and `collection_state`, as upstream raises. Task 5 should turn it into `Problem`.
   - A failing `interpret_slot_data` returns `generation_failed`, where upstream logs and carries on with possibly stale logic.
   - `hinted_in_logic` counts only the `hinted` group. Upstream's "Hinted" label also counted hinted glitched locations, so the Task 5 status strip may differ from UT's.
   - `TrackerException` isn't handled by name, because `worlds.tracker` isn't present for worlds to import. Anything it would raise reaches `generation_failed`.
5. **Sort settings aren't ported.** Entries use `custom_ut_sort` if the world has one, otherwise region then name. The spec mentions UT's sort settings, so the UI would need to re-sort for those. `hide_excluded` is also left to the UI.
6. **Task 5 reads `found_entrances_datastorage_key` itself** through `engine.world(slot)` and formats it, as upstream's client does. Only the callback is wrapped.

Coverage gaps:

7. **The osrs smoke test skips here.** It needs `requests`, which also blocks `ffmq`, `messenger` and `sm`. Only hk and oot exercised real worlds. The other two failures seen are `pokemon_emerald` (`pkg_resources`), `soe` (`pyevermizer`) and `zillion` (`zilliandomizer`). Per instructions I added no dependencies.
8. **No third-party apworlds or parity data were tested,** and that's where the owner's group mostly plays. The yamlless, regeneration and glitched tests use monkeypatched hooks on the test world, not real worlds that implement those hooks. Parity with UT remains deferred, as the spec says.
