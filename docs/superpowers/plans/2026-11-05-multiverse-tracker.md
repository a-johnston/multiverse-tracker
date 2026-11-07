# Multiverse Tracker Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a desktop Archipelago tracker and a BK hint bot over one logic engine, as a full alternative to Universal Tracker.

**Architecture:** A PySide6 UI talks JSON lines to a session process that embeds pinned Archipelago source and runs networking plus logic. The bot is the same engine and networking with a policy layer, run as a child of the UI or headless.

**Tech Stack:** Python 3.12–3.13, PySide6, Archipelago 0.6.8 source, `uv`, pytest, pytest-qt, pytest-asyncio.

**Spec:** `docs/superpowers/specs/2026-11-05-multiverse-tracker-design.md`

**Checkpoint:** All 15 tasks are implemented. The checkbox recipes below are retained as written; completion and review state is tracked in `docs/handoff/progress.md`. Real-seed parity and the checks in `docs/manual-verification.md` are still with the owner.

## Global Constraints

- `requires-python = ">=3.12,<3.14"`.
- Archipelago tag `0.6.8`, tarball `https://github.com/ArchipelagoMW/Archipelago/archive/refs/tags/0.6.8.tar.gz`, sha256 `2e957e6cd466d311a3db05f71d4a7525c71858ddfe0eebb7465380a1fa80c3ff`.
- Runtime deps copy Archipelago's pins: `colorama==0.4.6 websockets==13.1 PyYAML==6.0.3 jellyfish==1.2.1 jinja2==3.1.6 schema==0.7.8 bsdiff4==1.2.6 platformdirs==4.10.1 certifi==2026.2.25 orjson==3.11.7 typing_extensions==4.15.0 pyshortcuts==1.9.7 pathspec==1.0.4`. No Kivy, KivyMD, Cython or Pymem.
- Set `SKIP_REQUIREMENTS_UPDATE=1` before importing any Archipelago module.
- Only `multiverse_tracker.ui` may import Qt. `ui` must not import Archipelago. Tests enforce both.
- Never log, echo or publish the admin password. Never show location contents the player hasn't been told about.
- Respect `disable_ut` and `_read_race_mode`. Never issue requests that wake a sleeping room.
- BK defaults are constants in `src/multiverse_tracker/bot/settings.py`, not user configuration.
- Port upstream logic rather than classes (MIT). Keep attribution in `NOTICE`. Upstream reference: FarisTheAncient/Archipelago `d923c75`, `worlds/tracker/`.
- Run tests with `uv run pytest`. `-m integration` marks tests that start a real server. All commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. An apworld calling `print()` during generation must not corrupt the JSON pipe (Task 5 test).
2. A room that sleeps or drops mid-session must show as disconnected and reconnect, not crash or spend hints (Tasks 5 and 13 tests).
3. Slot names with spaces, apostrophes or non-ASCII characters must work in admin commands (Task 12 test).
4. A connected game with no installed world or no YAML must leave the console usable and say what's missing (Task 5 test).
5. Large data packages and frequent snapshots must not lag, and refreshes must keep scroll position and selection (Tasks 3 and 8 tests).

---

## File Structure

```
pyproject.toml, README.md, NOTICE, LICENSE (MIT)
src/multiverse_tracker/
  cli.py                 entry point, argument parsing
  paths.py               app data directories
  settings.py            persisted last address/name, worlds_dir, players_dir
  address.py             address normalization
  fuzzy.py               fzf-style matcher
  ap/bootstrap.py        fetch, verify, activate Archipelago; sync apworlds
  engine/snapshot.py     typed logic results
  engine/logic.py        generation, evaluate, candidates
  engine/explain.py      explain and logical-path ports
  session/protocol.py    JSON-line messages and pipe setup
  session/runner.py      single logic worker thread with coalescing
  session/client.py      CommonContext subclass
  session/commands.py    client command processor
  session/seed_store.py  per-seed ignored/manual persistence
  session/__main__.py    session process
  bot/settings.py        BK constants
  bot/policy.py          state machine
  bot/store.py           state file and lock
  bot/ranking.py         hint choice
  bot/presence.py        best-effort connected tracking
  bot/admin.py           admin session
  bot/runner.py          per-slot connections, tick, grants
  bot/__main__.py        bot process
  ui/app.py, ui/main_window.py, ui/connection_bar.py, ui/session_host.py
  ui/status_strip.py, ui/checks_pane.py, ui/hints_pane.py, ui/console_pane.py
  ui/command_line.py, ui/routing.py, ui/bot_pane.py
tests/
  fixtures/worlds/mvt_testworld/__init__.py
  fixtures/players/*.yaml
  conftest.py            ap_home, generated_seed, local_server fixtures
docs/hosting-the-bot.md
tools/parity.py
```

---

### Task 1: Project scaffold and Archipelago bootstrap

Task 1 proves the riskiest assumption, which was never run during design: Archipelago imports as a library, without Kivy or Cython. **If `test_imports_without_kivy` can't pass, stop and report before continuing.**

**Files:**
- Create: `pyproject.toml`, `LICENSE`, `NOTICE`, `src/multiverse_tracker/__init__.py`, `src/multiverse_tracker/paths.py`, `src/multiverse_tracker/ap/bootstrap.py`, `tests/conftest.py`, `tests/fixtures/worlds/mvt_testworld/__init__.py`, `tests/fixtures/players/alice.yaml`, `tests/fixtures/players/bob.yaml`
- Test: `tests/test_bootstrap.py`

**Interfaces:**
- Produces: `paths.data_dir() -> Path`, using `platformdirs.user_data_dir("multiverse-tracker")`, overridable with env `MULTIVERSE_TRACKER_HOME`.
- Produces: `bootstrap.ensure_archipelago(data: Path, fetch: Callable[[str, Path], None] = download) -> Path` returning the source directory.
- Produces: `bootstrap.sync_worlds(sources: Iterable[Path], data: Path) -> None`.
- Produces: `bootstrap.activate(ap: Path, data: Path) -> None`, and `class BootstrapError(Exception)`.
- Produces fixtures: `ap_home` (session scope; a data dir with Archipelago active and the test world synced).

The test world, game `"MVT Test World"`, base id `7_770_000`, as a minimal `World` with default options:

| Region | Rule | Locations |
|---|---|---|
| Menu | none | `Free 1`, `Free 2`, `Junk Spot` (`LocationProgressType.EXCLUDED`) |
| Cave | `Cave Key` | `Cave 1`, `Cave 2`, `Cave 3` |
| Vault | `Left Half` and `Right Half` | `Vault 1` to `Vault 4` |
| Tower | `Lamp` | `Tower 1`, event `Victory` |

Progression items: `Cave Key`, `Left Half`, `Right Half`, `Lamp`. Remaining pool is filler `Rupee`. Completion: has `Victory`. `alice.yaml` and `bob.yaml` set `name:` to `Alice` and `Bob`, `game: MVT Test World`, and `non_local_items: [Cave Key, Left Half, Right Half, Lamp]`, so a player's own Free checks never hand them their own progression and tests stay deterministic. `pyproject.toml` sets pytest `asyncio_mode = "auto"` and registers the `integration` marker, with pytest, pytest-qt and pytest-asyncio in the dev group.

- [ ] **Step 1: Write the failing tests**

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_bootstrap.py -v`. Expected: FAIL, module not found.

- [ ] **Step 3: Implement bootstrap**

`ensure_archipelago`: download to a temp file, verify sha256, extract with `tarfile.extractall(filter="data")` stripping the top folder into `archipelago-0.6.8/`, then atomic rename. Network failure raises `BootstrapError` naming the URL. `activate`: set `SKIP_REQUIREMENTS_UPDATE=1`, insert `ap` in `sys.path`, import `Utils`, and set `local_path.cached_path = str(ap)` and `user_path.cached_path = home_path.cached_path = str(data)`. Setting these must happen before `worlds` is imported, because `worlds.user_folder` is computed at import. `data/worlds/` holds synced apworlds, which `worlds` loads as `user_path("worlds")`. `sync_worlds` copies both `.apworld` files and world folders, skipping unchanged by mtime and size. Console script: `multiverse-tracker = multiverse_tracker.cli:main`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_bootstrap.py -v`. Expected: PASS. Confirm `_speedups` falling back to pure Python only produces a warning.

- [ ] **Step 5: Commit**: `feat: bootstrap pinned Archipelago as a library`

---

### Task 2: Address normalization and app settings

**Files:**
- Create: `src/multiverse_tracker/address.py`, `src/multiverse_tracker/settings.py`
- Test: `tests/test_address.py`, `tests/test_settings.py`

**Interfaces:**
- Produces: `address.normalize(text: str, default_host: str = "archipelago.gg") -> str`, raising `address.InvalidAddress` with a user-readable message.
- Produces: `settings.AppSettings` dataclass with `last_address: str = ""`, `last_name: str = ""`, `worlds_dirs: list[str]`, `players_dir: str = ""`; `settings.load(path) -> AppSettings`; `settings.save(path, value) -> None` (atomic; corrupt file loads defaults with a logged warning).

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize(
    "raw,want",
    [
        ("57814", "archipelago.gg:57814"),
        ("57814'", "archipelago.gg:57814"),
        (":57814", "archipelago.gg:57814"),
        ("  57814\n", "archipelago.gg:57814"),
        ("archipelago.gg:57814", "archipelago.gg:57814"),
        ("archipelago.gg:archipelago.gg:57814", "archipelago.gg:57814"),
        ("/connect archipelago.gg:57814", "archipelago.gg:57814"),
        ("archipelago://Adam:pw@archipelago.gg:57814", "archipelago.gg:57814"),
        ("localhost:38281", "localhost:38281"),
        ("[::1]:38281", "[::1]:38281"),
    ],
)
def test_normalize(raw, want):
    assert normalize(raw) == want


@pytest.mark.parametrize("raw", ["abc", "", "99999", "0", "archipelago.gg:"])
def test_invalid(raw):
    with pytest.raises(InvalidAddress):
        normalize(raw)


def test_settings_round_trip(tmp_path): ...  # name and address survive separately
def test_corrupt_settings_load_defaults(tmp_path): ...
```

- [ ] **Step 2: Run to verify failure.** `uv run pytest tests/test_address.py tests/test_settings.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement both modules.** Strip a `/connect ` prefix and URL scheme/credentials first. If no recognizable host remains, use `default_host` with the last digit run as the port.
- [ ] **Step 4: Run to verify pass.** Expected: PASS.
- [ ] **Step 5: Commit**: `feat: normalize addresses and persist app settings`

---

### Task 3: Fuzzy matcher

**Files:**
- Create: `src/multiverse_tracker/fuzzy.py`
- Test: `tests/test_fuzzy.py`

**Interfaces:**
- Produces: `fuzzy.Match(text: str, score: int, positions: tuple[int, ...])`.
- Produces: `fuzzy.match(query: str, candidates: Iterable[str], limit: int = 50) -> list[Match]`, sorted by score, then shorter text, then alphabetically. An empty query returns the first `limit` in alphabetical order.

- [ ] **Step 1: Write the failing tests**

```python
NAMES = [
    "Golden Scale",
    "Greg the Green Rupee",
    "Big Red Rug",
    "Bag of Gregarious Eggs",
]


def test_greg_without_trailing_space():
    assert match("greg", NAMES)[0].text == "Greg the Green Rupee"


def test_case_insensitive():
    assert match("GREG", NAMES)[0].text == "Greg the Green Rupee"


def test_subsequence_required():
    assert match("zzz", NAMES) == []


def test_word_boundary_beats_mid_word():
    assert match("gr", ["Bigram", "Green"])[0].text == "Green"


def test_consecutive_beats_scattered():
    assert match("lamp", ["Lamp Oil", "Large Amphora Map"])[0].text == "Lamp Oil"


def test_positions_mark_matched_characters():
    assert match("gtg", ["Greg the Green"])[0].positions == (0, 5, 9)


def test_twenty_thousand_candidates_are_fast():
    names = [f"Location {i} of Region {i % 97}" for i in range(20_000)]
    start = time.perf_counter()
    match("reg 42", names)
    assert time.perf_counter() - start < 0.1
```

- [ ] **Step 2: Run to verify failure.** Expected: FAIL.
- [ ] **Step 3: Implement.** Quick subsequence prefilter, then dynamic-programming scoring with bonuses for start, word boundary and consecutive characters. Limit work with `heapq.nlargest`.
- [ ] **Step 4: Run to verify pass.** Expected: PASS. If the speed test is marginal, cache lowercase names rather than loosen the limit.
- [ ] **Step 5: Commit**: `feat: add fzf-style fuzzy matcher`

---

### Task 4: Logic engine

**Files:**
- Create: `src/multiverse_tracker/engine/snapshot.py`, `src/multiverse_tracker/engine/logic.py`
- Test: `tests/test_engine.py`

**Interfaces:**
- Consumes: `ap_home`, the test world.
- Produces in `snapshot.py`:
  - `LocationGroup(StrEnum)`: `default, hinted, excluded, excluded_glitched, hinted_glitched, glitched, unconnected`, sorted in that order.
  - `Entry(id: int | None, name: str, region: str, group: LocationGroup)`.
  - `GoMode(StrEnum)`: `yes, glitched, no`.
  - `Snapshot(entries: tuple[Entry, ...], in_logic_ids: frozenset[int], glitched_ids: frozenset[int], hinted_in_logic: int, go_mode: GoMode, stuck_count: int)`.
  - `ReceivedItem(item: int, location: int, player: int, flags: int)`.
- Produces in `logic.py`:
  - `LoadProblem(StrEnum)`: `disabled, no_world, no_yaml, game_mismatch, generation_failed`.
  - `LoadResult(problem: LoadProblem | None, message: str, location_mismatch: bool)`.
  - `class LogicEngine(players_dir: Path)` with no module or class-level mutable state, and methods:
    - `prepare() -> None`: generates all YAMLs once; no YAMLs or a bad YAML is recorded, not raised.
    - `slot_names() -> list[str]`
    - `load_slot(slot_name, game, slot_data, server_locations: set[int]) -> LoadResult`
    - `evaluate(slot_name, items, missing: set[int], ignored=frozenset(), manual=(), hinted=frozenset(), count_excluded=False) -> Snapshot`
    - `progression_pool(slot_name) -> list[tuple[int, str]]` returning id and name for every progression copy in the pool
    - `count_with(slot_name, items, missing, extra_names: Iterable[str] = (), without_names: Iterable[str] = (), count_excluded=False) -> int`
    - `apply_found_entrances(slot_name, key, value) -> None`
    - `world(slot_name)`, `collection_state(slot_name, items)` for the explain port

Port `TMain`, `run_generator`, `initalize_tracker_core`, `regen_slots` and the first half of `updateTracker` from upstream `TrackerCore.py`, including `generation_is_fake`, `re_gen_passthrough`, `enforce_deferred_connections`, `interpret_slot_data`, `ut_can_gen_without_yaml`, `disable_ut`, `glitches_item_name`, `location_id_to_alias`, `custom_ut_sort`. Merge the two near-identical reachable-location loops. `stuck_count` is computed ignoring `ignored` and `manual`, and counts missing, normal-logic, non-excluded locations plus reachable unconnected entrances.

Fix on the way: no `raise "string"`, no `sys.argv` mutation (`mystery_argparse` takes `argv`), no unbound `region` in error paths, no markup strings.

- [ ] **Step 1: Write the failing tests**

```python
ID = lambda name: engine.world("Alice").location_name_to_id[name]

def test_start_state(engine):  # fixture: prepared engine, Alice loaded, nothing received
    snap = engine.evaluate("Alice", [], ALL_LOCATIONS)
    assert names(snap, LocationGroup.default) == {"Free 1", "Free 2"}
    assert names(snap, LocationGroup.excluded) == {"Junk Spot"}
    assert snap.stuck_count == 2

def test_item_unlocks_region(engine):
    snap = engine.evaluate("Alice", [received("Cave Key")], ALL_LOCATIONS)
    assert {"Cave 1", "Cave 2", "Cave 3"} <= names(snap)

def test_partial_chain_unlocks_nothing(engine):
    snap = engine.evaluate("Alice", [received("Left Half")], ALL_LOCATIONS)
    assert not {"Vault 1"} & names(snap)

def test_stuck_count_ignores_ignored_and_manual(engine):
    snap = engine.evaluate("Alice", [], ALL_LOCATIONS, ignored={ID("Free 1")}, manual=["Cave Key"])
    assert snap.stuck_count == 2
    assert "Free 1" not in names(snap) and "Cave 1" in names(snap)

def test_count_excluded_option(engine):
    assert engine.evaluate("Alice", [], ALL_LOCATIONS, count_excluded=True).stuck_count == 3

def test_hinted_group(engine):
    snap = engine.evaluate("Alice", [], ALL_LOCATIONS, hinted={ID("Free 1")})
    assert names(snap, LocationGroup.hinted) == {"Free 1"}

def test_two_slots_are_independent(engine):
    engine.load_slot("Bob", GAME, {}, set(ALL_LOCATIONS))
    assert engine.evaluate("Alice", [received("Cave Key")], ALL_LOCATIONS).stuck_count == 5
    assert engine.evaluate("Bob", [], ALL_LOCATIONS).stuck_count == 2

def test_location_mismatch_is_reported(engine):
    assert engine.load_slot("Alice", GAME, {}, {1, 2, 3}).location_mismatch is True

def test_missing_yaml(engine): assert engine.load_slot("Nobody", GAME, {}, set()).problem is LoadProblem.no_yaml
def test_unknown_game(engine): assert engine.load_slot("Alice", "No Such Game", {}, set()).problem is LoadProblem.no_world
def test_failed_apworld_is_named(...): ...   # a world in worlds.failed_world_loads matching the game: the no_world message names it and the load failure, not just "not installed"
def test_disable_ut_respected(...): ...  # monkeypatch disable_ut on the world class; problem is disabled
def test_yamlless_world(...): ...        # ut_can_gen_without_yaml with interpret_slot_data; loads from slot_data alone
def test_glitched_logic(...): ...        # glitches_item_name separates glitched entries, excluded from stuck_count
```

- [ ] **Step 2: Run to verify failure.** `uv run pytest tests/test_engine.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement `snapshot.py` and `logic.py`.**
- [ ] **Step 4: Run to verify pass.** Expected: PASS.
- [ ] **Step 5: Add a bundled-world smoke test.** Parametrize over `hk`, `oot`, `osrs`, with default options: `prepare`, `load_slot`, `evaluate` return non-empty results. Mark `integration`. Skip with a clear reason if a world's dependencies are missing.
- [ ] **Step 6: Commit**: `feat: add logic engine ported from Universal Tracker`

---

### Task 5: Session process

**Files:**
- Create: `src/multiverse_tracker/session/protocol.py`, `session/runner.py`, `session/client.py`, `session/__main__.py`
- Modify: `tests/conftest.py`
- Test: `tests/test_protocol.py`, `tests/test_session.py`

**Interfaces:**
- Consumes: `LogicEngine`, `Snapshot`, `bootstrap`.
- Produces in `protocol.py`: `open_pipe() -> tuple[reader, writer]`, and dataclass messages with `to_json()` / `from_json()`:
  - UI to session: `Connect(address, name, password)`, `Disconnect()`, `Input(text)`, `SetHintStatus(player, location, status)`, `Ignore(location_id)`, `SubmitPassword(password)`, `Shutdown()`.
  - Session to UI: `Status(state: "disconnected"|"connecting"|"connected"|"error", message)`, `Connected(address, name, game, slot, team, seed)`, `PasswordRequired()`, `SnapshotMsg(entries, counts, go_mode, bk_status)`, `Hints(rows)`, `Printed(parts, kind)`, `Names(items, item_groups, locations, commands)`, `Problem(kind, message)`.
  - `open_pipe` duplicates the real stdout for protocol use and then points `sys.stdout` and fd 1 at stderr, so `print()` from worlds can't reach the pipe.
- Produces in `runner.py`: `LogicRunner` with one worker thread, `async run(fn, *args)`, and `request_update()` coalescing bursts into one evaluation.
- Produces in `client.py`: `class SessionClient(CommonContext)`, tags `{"AP", "Tracker"}`, `game = ""`, `items_handling = 0b111`. Overrides `server_auth`, `on_package`, `on_print_json`, `disconnect`, `handle_connection_loss`. Never calls `run_gui`.
- Produces fixtures: `generated_seed` (`.archipelago` built from the fixture YAMLs through `Generate` and `Main.main(args, seed, baked_server_options={"server_password": "testpass"})`) and `local_server(port)` (real `MultiServer.py` subprocess with `--use_embedded_options --disable_save`, which also exercises the embedded-password route hosted rooms use).

Port `on_package` from upstream, minus map handling. Evaluation runs on `LogicRunner`, so the event loop keeps answering pings.

- [ ] **Step 1: Write the failing tests**

```python
def test_message_round_trip(): ...  # every message type


@pytest.mark.integration
async def test_connect_gets_snapshot_and_names(session, local_server):
    await session.send(Connect(local_server.address, "Alice", ""))
    connected = await session.expect(Connected)
    assert connected.game == "MVT Test World"
    snap = await session.expect(SnapshotMsg)
    assert {"Free 1", "Free 2"} <= {e["name"] for e in snap.entries}
    names = await session.expect(Names)
    assert "Cave Key" in names.items


@pytest.mark.integration
async def test_world_print_does_not_corrupt_pipe(session, local_server, printing_world):
    await session.send(Connect(local_server.address, "Alice", ""))
    await session.expect(SnapshotMsg)  # a parse error would fail here


@pytest.mark.integration
async def test_server_loss_reports_and_reconnects(session, local_server):
    await session.send(Connect(local_server.address, "Alice", ""))
    await session.expect(SnapshotMsg)
    local_server.stop()
    await session.expect_status("disconnected")
    local_server.start()
    await session.expect(Connected, timeout=30)


@pytest.mark.integration
async def test_missing_yaml_keeps_console_working(session_no_yaml, local_server):
    await session_no_yaml.send(Connect(local_server.address, "Alice", ""))
    problem = await session_no_yaml.expect(Problem)
    assert "yaml" in problem.message.lower() and "players" in problem.message.lower()
    await session_no_yaml.send(Input("!players"))
    await session_no_yaml.expect(Printed)


@pytest.mark.integration
async def test_password_prompt(session, passworded_server): ...
```

- [ ] **Step 2: Run to verify failure.** `uv run pytest tests/test_protocol.py tests/test_session.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement `protocol.py`, `runner.py`, `client.py`, `__main__.py` and fixtures.** A bad session never exits silently: unhandled errors produce `Problem` before exit. The client calls `set_notify` on `mvt_bk_{team}_{slot}` and carries its value in `SnapshotMsg.bk_status`, as display only. `disconnect` after intentional `Disconnect` doesn't reconnect.
- [ ] **Step 4: Run to verify pass.** Expected: PASS.
- [ ] **Step 5: Commit**: `feat: add session process over JSON pipe`

---

### Task 6: Client commands and per-seed persistence

**Files:**
- Create: `src/multiverse_tracker/session/commands.py`, `session/seed_store.py`, `src/multiverse_tracker/engine/explain.py`
- Modify: `session/client.py`
- Test: `tests/test_commands.py`, `tests/test_seed_store.py`

**Interfaces:**
- Consumes: `SessionClient`, `LogicEngine.world`, `LogicEngine.collection_state`.
- Produces: `SeedStore(path)` with `load(seed, team, slot) -> SeedData(ignored: set[int], manual: list[str])` and `save(...)`.
- Produces: `TrackerCommands(ClientCommandProcessor)` with `_cmd_inventory`, `_cmd_prog_inventory`, `_cmd_event_inventory`, `_cmd_event_locations`, `_cmd_manually_collect`, `_cmd_reset_manually_collect`, `_cmd_ignore`, `_cmd_ignore_all`, `_cmd_unignore`, `_cmd_list_ignored`, `_cmd_reset_ignored`, `_cmd_explain`, `_cmd_explain_more`, `_cmd_get_logical_path`. Drop `_cmd_faris_asked`, map commands and `tracker_addons`. Add `_cmd_debug_info` with the same diagnostic content as `faris_asked`.
- Produces: `explain.explain(engine, slot, name, items)`, `explain.explain_more(...)`, `explain.logical_path(...)`, returning `Printed`-compatible parts rather than writing to a UI.

- [ ] **Step 1: Write the failing tests**

```python
async def test_ignore_removes_from_snapshot_and_persists(...): ...
async def test_ignored_restored_after_reconnect(...): ...
async def test_manual_item_changes_logic_not_received(...): ...
async def test_explain_blocked_in_race_mode(...): ...      # stored_data _read_race_mode True gives a message, no explanation
async def test_get_logical_path_unknown_name_is_friendly(...): ...
def test_seed_store_keys_by_seed_team_slot(tmp_path): ...
```

- [ ] **Step 2: Run to verify failure.** Expected: FAIL.
- [ ] **Step 3: Implement, porting from upstream `TrackerClient.py` command and explain code.**
- [ ] **Step 4: Run to verify pass.** Expected: PASS.
- [ ] **Step 5: Commit**: `feat: port tracker commands and per-seed persistence`

---

### Task 7: UI shell, docking and connection bar

**Files:**
- Create: `src/multiverse_tracker/ui/app.py`, `ui/main_window.py`, `ui/connection_bar.py`, `ui/session_host.py`, `src/multiverse_tracker/cli.py`
- Test: `tests/ui/test_main_window.py`, `tests/ui/test_connection_bar.py`, `tests/ui/test_session_host.py`, `tests/test_boundaries.py`

Use `QT_QPA_PLATFORM=offscreen` in `tests/ui/conftest.py`.

**Interfaces:**
- Consumes: `address.normalize`, `settings`, session protocol.
- Produces: `MainWindow(host: SessionHost, settings_path: Path)` with `docks: dict[str, QDockWidget]` for `"Checks"`, `"Hints"`, `"Console"` holding placeholder widgets until Task 8, and `add_pane(name, widget, *, hidden=False)`.
- Produces: `SessionHost(QObject)` using `QProcess` on `sys.executable -m multiverse_tracker.session`. Signal `message(object)`, slots `send(msg)`, and `crashed(str)`.
- Produces: `cli.main()`: `multiverse-tracker [url] [--name N] [--password P]` launching the UI, and `multiverse-tracker bot ...` dispatching before any Qt import.

- [ ] **Step 1: Write the failing tests**

```python
def test_first_launch_is_one_tabbed_pane(window):
    tabified = window.tabifiedDockWidgets(window.docks["Checks"])
    assert set(tabified) == {window.docks["Hints"], window.docks["Console"]}
    assert not window.docks["Checks"].isHidden()

def test_layout_survives_restart(qtbot, tmp_path, host):
    w = MainWindow(host, tmp_path / "s.json"); w.splitDockWidget(w.docks["Checks"], w.docks["Console"], Qt.Vertical); w.close()
    again = MainWindow(host, tmp_path / "s.json")
    assert again.docks["Console"] not in again.tabifiedDockWidgets(again.docks["Checks"])

def test_paste_is_normalized(bar, qtbot):
    QApplication.clipboard().setText("57814'")
    bar.address.setFocus(); bar.address.selectAll(); bar.address.paste()
    assert bar.address.text() == "archipelago.gg:57814"

def test_paste_over_selected_port_does_not_duplicate_host(bar):
    bar.address.setText("archipelago.gg:1234")
    bar.address.setSelection(15, 4)
    QApplication.clipboard().setText("archipelago.gg:57814")
    bar.address.paste()
    assert bar.address.text() == "archipelago.gg:57814"

def test_defaults_from_settings(...): ...       # address and name prefilled independently
def test_invalid_address_shows_error_no_connect(...): ...
def test_enter_connects(...): ...
def test_cli_url_and_name_prefill(...): ...
def test_connected_saves_name_and_address(...): ...
def test_session_crash_shows_error_and_restarts(...): ...
def test_password_required_prompts(...): ...
```

```python
# tests/test_boundaries.py, run in subprocesses
def test_ui_does_not_import_archipelago(): ...  # import multiverse_tracker.ui.app; "BaseClasses" not in sys.modules
def test_bot_does_not_import_qt(): ...  # added in Task 13 once bot exists
```

- [ ] **Step 2: Run to verify failure.** Expected: FAIL.
- [ ] **Step 3: Implement.** `QMainWindow` with `setDockNestingEnabled(True)`, `AnimatedDocks` off, and `saveState()` plus `saveGeometry()` stored as base64 in a separate `ui_state.json`. Bump the `saveState` version constant only when pane names change. `connection_bar` uses `QLineEdit.textEdited`: when an edit adds two or more characters (a paste, not typing), normalize the whole text, and leave it unchanged on `InvalidAddress` until connect is attempted. Don't normalize on single keystrokes, because `5` would become a full address mid-typing.
- [ ] **Step 4: Run to verify pass.** Expected: PASS.
- [ ] **Step 5: Commit**: `feat: add main window, docking and connection bar`

---

### Task 8: Checks, Hints, Console panes and status strip

**Files:**
- Create: `src/multiverse_tracker/ui/checks_pane.py`, `ui/hints_pane.py`, `ui/console_pane.py`, `ui/status_strip.py`
- Modify: `ui/main_window.py`
- Test: `tests/ui/test_panes.py`

**Interfaces:**
- Consumes: `SnapshotMsg`, `Hints`, `Printed`.
- Produces: `ChecksPane.apply(msg)`, `HintsPane.apply(msg)`, `ConsolePane.append(msg)`, `StatusStrip.apply(msg)`. Signals: `ChecksPane.ignore_requested(int)`, `HintsPane.status_changed(player, location, status)`, `ChecksPane.explain_requested(str)`.

Use `QAbstractItemModel`-based views, not list widgets. Colors come from one palette constant; entries are grouped in `LocationGroup` order. Hints rows hold real location ids, never parsed from display text.

- [ ] **Step 1: Write the failing tests**

```python
def test_checks_groups_in_priority_order(qtbot): ...
def test_refresh_keeps_scroll_and_selection(qtbot):
    pane = ChecksPane()
    pane.apply(snapshot_of(500))
    pane.view.verticalScrollBar().setValue(200)
    select(pane, "Location 250")
    pane.apply(snapshot_of(499))
    assert pane.view.verticalScrollBar().value() == pytest.approx(200, abs=2)
    assert selected_name(pane) == "Location 250"


def test_right_click_ignore_emits_id(qtbot): ...
def test_explain_action_emits_name(qtbot): ...
def test_hints_show_logic_state(
    qtbot,
): ...  # Found / In logic / Not in logic from real ids
def test_hint_priority_edit_emits(qtbot): ...
def test_console_renders_json_parts_as_colored_text(qtbot): ...
def test_console_escapes_html_in_chat(qtbot):
    pane.append(printed("<b>x</b>"))
    assert "<b>x</b>" in pane.view.toPlainText()


def test_console_caps_history_and_keeps_position(qtbot): ...
def test_status_strip_counts_and_bk_status(qtbot): ...
```

- [ ] **Step 2: Run to verify failure.** Expected: FAIL.
- [ ] **Step 3: Implement panes and wire them into `MainWindow`.** Right-click Explain sends `Input("/explain <name>")`.
- [ ] **Step 4: Run to verify pass.** Expected: PASS.
- [ ] **Step 5: Commit**: `feat: add checks, hints and console panes`

---

### Task 9: Command line with fuzzy completion

**Files:**
- Create: `src/multiverse_tracker/ui/command_line.py`
- Modify: `ui/console_pane.py`
- Test: `tests/ui/test_command_line.py`

**Interfaces:**
- Consumes: `fuzzy.match`, `Names`.
- Produces: `CommandLine(QLineEdit)` with `set_names(names)` and signal `submitted(str)`. Also pure `completion_context(text) -> tuple[Literal["command","item","location","none"], str, int]`, returning the kind, the query and the start offset to replace.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("text,kind,query", [
    ("!hint greg", "item", "greg"),
    ("!hint_location big ch", "location", "big ch"),
    ("!hi", "command", "!hi"),
    ("/ign", "command", "/ign"),
    ("hello there", "none", ""),
])
def test_context(text, kind, query): ...

def test_greg_suggests_without_trailing_space(qtbot, line):
    line.set_names(names(items=["Greg the Green Rupee", "Golden Scale"]))
    qtbot.keyClicks(line, "!hint greg")
    assert line.popup_items()[0] == "Greg the Green Rupee"

def test_enter_sends_exact_name_from_selection(qtbot, line): ...   # submitted == "!hint Greg the Green Rupee"
def test_enter_with_no_selection_sends_text_as_typed(...): ...
def test_escape_closes_popup_keeps_text(...): ...
def test_up_down_recalls_history_when_popup_closed(...): ...
def test_matched_characters_are_highlighted(...): ...
```

- [ ] **Step 2: Run to verify failure.** Expected: FAIL.
- [ ] **Step 3: Implement with a custom popup above the line.** Don't use `QCompleter`, which can't do this scoring and highlighting.
- [ ] **Step 4: Run to verify pass.** Expected: PASS.
- [ ] **Step 5: Verify the install.** Run `uv tool install --force .`, then `multiverse-tracker --help`. Expected: help prints with no Qt window and no network access.
- [ ] **Step 6: Commit**: `feat: add command line with fuzzy completion`

---

### Task 10: BK policy and state store

**Files:**
- Create: `src/multiverse_tracker/bot/settings.py`, `bot/policy.py`, `bot/store.py`
- Test: `tests/bot/test_policy.py`, `tests/bot/test_store.py`

**Interfaces:**
- Produces in `settings.py`: frozen `BkSettings` with the values below, and module constant `DEFAULTS = BkSettings()`.

```python
threshold: int = 0
stuck_minutes: float = 10
cooldown_minutes: float = 30
rearm_at: int = 3
rearm_checks: int = 5
max_hints_per_slot: int = 10
count_excluded: bool = False
# Operational, also here so they're easy to adjust
tick_seconds: float = 5
hint_confirm_seconds: float = 15
max_candidate_attempts: int = 3
```

- Produces in `policy.py`:
  - `BkState(StrEnum)`: `armed, stuck, grant, cooldown`.
  - `SlotRecord` dataclass: `state, stuck_seconds, hints_used, last_grant_at, retry_after, peak_since_grant, checks_at_grant, last_tick, opted_out, paused`, JSON round-trippable.
  - `Observation(count: int, checks_done: int, eligible: bool, now: float)`.
  - `step(record, obs, settings) -> bool`: returns True when a grant should be attempted now.
  - `confirm_grant(record, obs)`, `fail_grant(record, obs, settings)`, `force_grant(record) -> bool`, `reset_cooldown(record, obs)`.
- Produces in `store.py`: `BotStateStore(dir: Path, seed: str)`, with `acquire() -> None` (raises `AlreadyRunning`), `release()`, `load(team, slot) -> SlotRecord`, `save(team, slot, record)`. Saves are atomic. A lock file holds the pid and is treated as stale if that pid is gone.

Rules from the spec, for transitions the tests don't determine: eligibility false holds the stuck timer rather than resetting it. `stuck -> armed` when count rises above threshold resets it. Cooldown re-arm tracking runs whether or not eligible. At the cap, `step` never returns True.

- [ ] **Step 1: Write the failing tests**

```python
S = BkSettings()


def obs(count, checks=0, eligible=True, at=0.0):
    return Observation(count, checks, eligible, at * 60)


def test_grant_after_stuck_time():
    r = SlotRecord()
    assert step(r, obs(0, at=0), S) is False and r.state is BkState.stuck
    assert step(r, obs(0, at=9), S) is False
    assert step(r, obs(0, at=10), S) is True and r.state is BkState.grant


def test_new_check_before_timer_returns_to_armed():
    r = SlotRecord()
    step(r, obs(0, at=0), S)
    step(r, obs(1, at=5), S)
    assert r.state is BkState.armed and r.stuck_seconds == 0


def test_timer_only_runs_while_eligible():
    r = SlotRecord()
    step(r, obs(0, at=0), S)
    step(r, obs(0, eligible=False, at=60), S)
    assert step(r, obs(0, at=61), S) is False


def test_zero_one_zero_cycle_earns_nothing():
    r = granted_at(10)
    for minute in range(40, 400, 10):
        assert step(r, obs(1 if minute % 20 else 0, at=minute), S) is False
    assert r.state is BkState.cooldown and r.hints_used == 1


def test_rearm_needs_cooldown_and_progress():
    r = granted_at(10)
    step(r, obs(5, at=15), S)
    assert r.state is BkState.cooldown  # progress, cooldown not elapsed
    step(r, obs(0, at=41), S)
    assert r.state in (BkState.armed, BkState.stuck)


def test_rearm_by_checks(): ...  # rearm_checks new checks, count never reached rearm_at
def test_cap_stops_grants(): ...
def test_failed_grant_retries_after_cooldown_without_spending(): ...
def test_force_grant_counts_against_cap(): ...
def test_record_round_trip(): ...
def test_restart_preserves_limits(
    tmp_path,
): ...  # save, new store, same hints_used and state
def test_second_instance_refused(tmp_path): ...
def test_stale_lock_is_taken(tmp_path): ...
def test_settings_are_one_editable_place():
    assert DEFAULTS.threshold == 0 and DEFAULTS.cooldown_minutes == 30
```

- [ ] **Step 2: Run to verify failure.** Expected: FAIL.
- [ ] **Step 3: Implement the three modules.** No I/O or wall clock in `policy.py`.
- [ ] **Step 4: Run to verify pass.** Expected: PASS.
- [ ] **Step 5: Commit**: `feat: add BK policy and state store`

---

### Task 11: Hint ranking

**Files:**
- Create: `src/multiverse_tracker/bot/ranking.py`
- Test: `tests/bot/test_ranking.py`

**Interfaces:**
- Consumes: `LogicEngine.progression_pool`, `LogicEngine.count_with`.
- Produces: `Ranked(item_id: int, name: str, unlock: int, necessity: int)`.
- Produces: `rank(engine, slot_name, items, missing, open_hint_item_ids: set[int]) -> list[Ranked]`.
- Produces: `Ranked.reason() -> str`, for logging only.

Sort key: `(-unlock, -necessity, name)`. Unlock is `count_with(extra=[name]) - count_with()`. Necessity is `count_with(extra=others) - count_with(extra=others, without=[name])`, where `others` is all candidates. Multiple copies of one item rank once.

- [ ] **Step 1: Write the failing tests**

```python
def test_prefers_biggest_unlock(engine):
    assert [r.name for r in rank(engine, "Alice", [], ALL, set())][:2] == [
        "Cave Key",
        "Lamp",
    ]


def test_chain_uses_necessity(engine):
    r = rank(engine, "Alice", [received("Cave Key"), received("Lamp")], ALL, set())
    assert [x.name for x in r] == [
        "Left Half",
        "Right Half",
    ]  # both zero unlock, tie by name
    assert r[0].unlock == 0 and r[0].necessity == 4


def test_half_collected_chain_now_unlocks(engine):
    r = rank(engine, "Alice", [received("Left Half")], ALL, set())
    assert next(x for x in r if x.name == "Right Half").unlock == 4


def test_received_items_excluded(engine): ...
def test_open_hints_excluded(engine): ...
def test_nothing_left_returns_empty(engine): ...
def test_order_is_stable_across_runs(engine): ...
```

- [ ] **Step 2: Run to verify failure.** Expected: FAIL.
- [ ] **Step 3: Implement `rank`.** Keep it independent of network and policy, because the owner expects to revisit it.
- [ ] **Step 4: Run to verify pass.** Expected: PASS.
- [ ] **Step 5: Commit**: `feat: rank hint candidates by unlock then necessity`

---

### Task 12: Presence and admin session

**Files:**
- Create: `src/multiverse_tracker/bot/presence.py`, `bot/admin.py`
- Test: `tests/bot/test_presence.py`, `tests/bot/test_admin.py`

**Interfaces:**
- Produces: `PresenceTracker(bot_tag: str)` with `on_join(slot, tags)`, `on_part(slot)`, `on_check(slot)`, `is_present(slot) -> bool`, `reset()`. `on_join` and `on_part` are fed from the admin connection only, so each broadcast counts once. `on_check` comes from each slot's own connection.
- Produces: `AdminSession(send: Callable[[str], Awaitable[None]], password: str, reply_seconds: float = 3)` with:
  - `async run(command: str) -> AdminResult`, with commands queued and run one at a time
  - `on_output(text: str) -> None`, fed from the designated connection's printed messages
  - `AdminResult(ok: bool, message: str)`, and `class AdminAuthError(Exception)`
- Produces: `hint_command(player: str, item_id: int) -> str`.

Recognize server replies: `Login successful`, `Password incorrect`, `You must first login`, `Remote administration is disabled`. A rejection triggers one login and one retry. Incorrect password or disabled administration raises `AdminAuthError`, whose text never contains the password.

- [ ] **Step 1: Write the failing tests**

```python
def test_presence_counts_nonbot_joins():
    p = PresenceTracker("MVTBot")
    p.on_join(1, ["AP", "Tracker", "MVTBot"])
    assert not p.is_present(1)
    p.on_join(1, ["AP"])
    assert p.is_present(1)
    p.on_part(1)
    assert not p.is_present(1)
    p.on_part(1)
    p.on_join(1, ["AP"])
    assert p.is_present(1)  # never below zero


def test_check_marks_present(): ...


@pytest.mark.parametrize("name", ["Riley", "Riley Smith", "O'Neil", "Zoë 🐸"])
def test_hint_command_round_trips_through_shlex(name):
    cmd = hint_command(name, 123)
    assert cmd.startswith("!admin /hint ")
    assert shlex.split(cmd.removeprefix("!admin ")) == ["/hint", name, "123"]


async def test_logs_in_once_then_reuses(): ...
async def test_relogin_after_rejection(): ...  # another client took admin
async def test_wrong_password_raises_without_leaking(): ...
async def test_commands_run_in_order(): ...
```

- [ ] **Step 2: Run to verify failure.** Expected: FAIL.
- [ ] **Step 3: Implement both modules.**
- [ ] **Step 4: Run to verify pass.** Expected: PASS.
- [ ] **Step 5: Commit**: `feat: add presence tracking and admin session`

---

### Task 13: Bot runner and headless command

**Files:**
- Create: `src/multiverse_tracker/bot/runner.py`, `bot/__main__.py`
- Modify: `cli.py`, `tests/test_boundaries.py`, `session/protocol.py`
- Test: `tests/bot/test_runner.py`

**Interfaces:**
- Consumes: `LogicEngine`, `LogicRunner`, `rank`, `step` and friends, `BotStateStore`, `PresenceTracker`, `AdminSession`.
- Produces: `is_eligible(view: SlotView) -> bool`, with `SlotView(opted_out, paused, ut_disabled, race_mode, goal_reached, beaten, safety_ok, present)`.
- Produces: `BotRunner(address, password, players_dir, admin_slot: str | None, opt_out: set[str], store_dir, on_event, settings=DEFAULTS)`, where `admin_slot` is the host's slot from the Bot tab and headless defaults to the first slot by name, with `async start()`, `async stop()`, `async admin(command) -> AdminResult`, `async grant_now(slot)`, `set_paused(slot, bool)`, `set_opted_out(slot, bool)`, `reset_cooldown(slot)`.
- Produces in `protocol.py`: bot messages for Task 14: `BotStart(...)`, `BotStop()`, `BotAdmin(command)`, `BotGrantNow(slot)`, `BotSetPaused(slot, value)`, `BotSetOptedOut(slot, value)`, `BotResetCooldown(slot)`; and `BotStatus(running, message)`, `BotSlots(rows)`, `BotLog(line)`, `BotAdminOutput(text)`.
- Produces: `multiverse-tracker bot <address> --players-dir P [--admin-slot NAME] [--opt-out NAME ...] [--ipc]`, reading the password from env `MVT_ADMIN_PASSWORD`, or prompting without echo when interactive. Without `--ipc`, logs to stdout. Refuses to start without a password.

Behavior: slot names come from the YAMLs. Each slot gets a `BotSlotClient(CommonContext)` with tags `{"AP", "Tracker", "MVTBot"}`, `SetNotify` on `_read_hints_{team}_{slot}`, `_read_client_status_{team}_{slot}` and `_read_race_mode`. A slot whose YAML isn't in the room logs an error and is skipped. `load_slot` with `location_mismatch` sets `safety_ok=False` and logs it. Publish `mvt_bk_{team}_{slot}` with `{state, hints_used, cap, next_eligible_at}` and never read it back. Grant loop: rank, try up to `max_candidate_attempts`, confirm by a new matching hint within `hint_confirm_seconds`; `confirm_grant` on success, `fail_grant` on none. Race mode stops all grants. On connection loss: `presence.reset()`, reconnect with backoff, no request other than the websocket connection.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("field", ["opted_out", "paused", "ut_disabled", "race_mode", "goal_reached", "beaten"])
def test_each_blocker_makes_ineligible(field): ...
def test_not_present_or_unsafe_is_ineligible(): ...

@pytest.mark.integration
async def test_grants_one_hint_and_does_not_repeat(local_server, bot, player):
    # BkSettings(stuck_minutes=0, cooldown_minutes=0, tick_seconds=0.1)
    await player.connect("Alice"); await player.check("Free 1", "Free 2")
    hint = await player.expect_hint()
    assert hint.item_name == "Cave Key"
    await asyncio.sleep(1)
    assert await player.hint_count() == 1 and (await bot.record("Alice")).hints_used == 1

@pytest.mark.integration
async def test_no_hint_while_player_absent(...): ...
@pytest.mark.integration
async def test_name_with_spaces_gets_hint(...): ...
@pytest.mark.integration
async def test_ignore_cannot_fake_bk(...): ...      # player's /ignore changes nothing in the bot
@pytest.mark.integration
async def test_shared_admin_command_runs(...): ...  # bot.admin("/players") returns ok
@pytest.mark.integration
async def test_recovers_after_other_client_takes_admin(...): ...
@pytest.mark.integration
async def test_wrong_password_reports_no_grants(...): ...
@pytest.mark.integration
async def test_room_loss_keeps_state_and_reconnects(local_server, bot, player):
    ...; local_server.stop(); local_server.start()
    await bot.expect_connected(timeout=30)
    assert (await bot.record("Alice")).hints_used == 1

@pytest.mark.integration
async def test_location_mismatch_disables_slot(...): ...
@pytest.mark.integration
async def test_password_never_in_logs(caplog, capfd, ...): ...
async def test_second_bot_for_room_refused(...): ...
def test_bot_does_not_import_qt(): ...
```

- [ ] **Step 2: Run to verify failure.** `uv run pytest tests/bot/test_runner.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement the runner, `__main__` and CLI dispatch.** Tests inject settings through the constructor; nothing reads environment or files for BK values.
- [ ] **Step 4: Run to verify pass.** Expected: PASS.
- [ ] **Step 5: Commit**: `feat: add BK bot runner and headless command`

---

### Task 14: Bot tab and console routing

**Files:**
- Create: `src/multiverse_tracker/ui/bot_pane.py`, `ui/routing.py`
- Modify: `ui/main_window.py`, `ui/console_pane.py`, `ui/session_host.py`
- Test: `tests/ui/test_routing.py`, `tests/ui/test_bot_pane.py`

**Interfaces:**
- Consumes: bot messages from Task 13, `CommandLine`.
- Produces: `routing.route_console_input(text: str, bot_running: bool) -> Route(target: Literal["session","bot","drop"], text: str, notice: str | None)`.
- Produces: `BotHost(QObject)`, like `SessionHost`, running `-m multiverse_tracker.bot --ipc`. The password is sent as a message over the pipe, never as an argument, so it can't appear in process listings.
- Produces: `BotPane(host: BotHost)`: start/stop, password and players folder, slot table, per-slot Pause, Opt out, Grant now and Reset cooldown, admin command line, log. View menu item "Bot tab" reveals it, and the choice persists; hidden on first launch.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("text,running,target", [
    ("!admin /players", True, "bot"),
    ("!admin login secret", True, "drop"),
    ("!admin /players", False, "session"),
    ("!admin login secret", False, "session"),
    ("!hint Lamp", True, "session"),
    ("hello", True, "session"),
])
def test_routing(text, running, target): ...

def test_drop_notice_does_not_repeat_password():
    assert "secret" not in route_console_input("!admin login secret", True).notice

def test_bot_tab_hidden_on_first_launch(window): assert window.docks["Bot"].isHidden()
def test_bot_tab_can_be_enabled_and_persists(...): ...
def test_slot_table_shows_status_and_not_seen(...): ...
def test_grant_now_sends_message(...): ...
def test_pause_and_opt_out_send_messages(...): ...
def test_window_close_stops_bot(...): ...
def test_password_not_on_command_line(...): ...     # BotHost arguments exclude it
def test_pane_has_no_candidate_preview(...): ...    # BotSlots rows have no item fields before a grant
```

- [ ] **Step 2: Run to verify failure.** Expected: FAIL.
- [ ] **Step 3: Implement routing, `BotHost`, `BotPane` and wiring.** Admin output appears in the Bot tab's log and the Console.
- [ ] **Step 4: Run to verify pass.** Expected: PASS.
- [ ] **Step 5: Commit**: `feat: add bot tab and shared admin console`

---

### Task 15: Docs, parity harness and final verification

**Files:**
- Create: `README.md`, `docs/hosting-the-bot.md`, `tools/parity.py`
- Modify: `NOTICE`
- Test: `tests/test_parity_tool.py`

**Interfaces:**
- Produces: `tools/parity.py --ours-yamls DIR --ut-output FILE --address A --name N`: connects, prints our in-logic set, compares against a saved `--list` output from upstream, and exits non-zero on any difference, listing both sides. Real-seed runs wait for the owner's data, per the spec.

`docs/hosting-the-bot.md` covers: setting `server_options.server_password` before generating, optional high `hint_cost`, fixing rolled YAML options, Bot tab versus headless, join-message burst and slots appearing online, admin bump behavior, presence limits, room sleep and port changes, editing `bot/settings.py`.

- [ ] **Step 1: Write the failing test**

```python
def test_parity_reports_differences(
    tmp_path,
): ...  # comparison function: equal sets return 0; differences list both sides
```

- [ ] **Step 2: Run to verify failure.** Expected: FAIL.
- [ ] **Step 3: Implement the tool and write the docs.**
- [ ] **Step 4: Run the whole suite.** `uv run pytest` and `uv run pytest -m integration`. Expected: all PASS.
- [ ] **Step 5: Record what can't be automated.** In `docs/manual-verification.md`, a checklist for the owner:
  - Linux/Wayland: resize is smooth; paste works in every field; panes drag and split; layout and name survive a restart.
  - Clean machine: `uv tool install` works, first run downloads Archipelago.
  - Live archipelago.gg room generated with `server_password`: `!admin /hint` route, room sleep and reconnect.
  - Real-seed parity against UT with the owner's data.
- [ ] **Step 6: Commit**: `docs: add hosting guide, parity tool and verification checklist`
