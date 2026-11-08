# Simplification Pass Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Cut the tracker to a small core. The changes:
- Setup from the user's Archipelago folder.
- A version-matched managed Archipelago.
- Three plain connection fields with room-URL resolution.
- A read-only Players view fed by the WebHost tracker API, with a manual admin hint button.
- Fuzzy search and multi-key sorting in the Hints and Checks tables.

**Architecture:** The UI process stays free of Archipelago imports and talks to one session child process over the existing JSON-line protocol (`session/protocol.py`). The session process:
- owns the only server connection;
- resolves room URLs;
- polls the WebHost tracker API;
- evaluates logic for every slot that has a local YAML.

The bot child process, its per-player connections and all pass policy are deleted.

**Tech Stack:** Python 3.12+, PySide6, Archipelago source (downloaded, version from the user's install), pytest, pytest-qt, pytest-asyncio, ruff, ty.

**Spec:** `docs/superpowers/specs/2026-11-08-simplification-pass-design.md`

## Global Constraints

- **Archipelago boundary:** the UI never imports Archipelago or `CommonClient`. `tests/test_boundaries.py` enforces this and must keep passing; update its module lists as packages are deleted.
- **No auto-correct:** user input (address, slot name, password) is used exactly as typed. No normalization.
- **No hint policy:** no automatic hints, timers, rate limits, allowances, opt-outs or eligibility rules. The only per-player hint state is the in-flight "sent, not yet seen" set.
- **Hash approval:** never extract or run an Archipelago tarball whose SHA-256 isn't in the shipped table or approved by the user.
- **Passwords:** admin and room passwords are never written to settings or logs. Keep the session's existing redaction of `!admin login` text.
- **Polling:** poll `/api/tracker/<id>` every **65 s** (60 s server cache + 5 s grace). No manual refresh.
- **Counts:**
  - BK = In logic is 0.
  - In logic = `default` + `hinted` groups.
  - Glitched = `glitched` + `hinted_glitched` groups.
  - Excluded never counts.
- **Commands:** run tests with `QT_QPA_PLATFORM=offscreen uv run pytest`. Lint with `uv run ruff check src tests tools && uv run ruff format --check src tests tools`.
- **Commits:** end every message with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Work on a branch, `simplification-pass`, not `main`.

## Review Focus

1. **Writing into the user's Archipelago folder.** Pointing AP's `user_path` at the user's folder must not create or change files there (except AP's own `worlds/` mkdir if it's missing), and must never touch `host.yaml`. Test owned by Task 2.
2. **A room that is asleep or just woke.** `last_port` is `0` or stale for a few seconds. Resolution retries, then fails with a readable status, never connecting to port 0. Test owned by Task 5.
3. **A slot in the room with no local YAML, or a YAML with no slot.** Neither appears in Players. Neither stops the other rows from evaluating. Test owned by Task 7.
4. **Tracker API down or 404 mid-session.** The Players status line says so, the rows keep their last values, and the next poll retries. No crash and no console spam (one message per failure streak). Test owned by Task 7.
5. **Clicking "Hint next best" twice quickly.** The second click must not send the same item. Test owned by Task 7.

---

### Task 1: Settings shape and reading the installed version

**Files:**
- Create: `src/multiverse_tracker/ap/install.py`
- Modify: `src/multiverse_tracker/settings.py`
- Test: `tests/test_install.py`, `tests/test_settings.py`

**Interfaces:**
- Produces:
  - `ap.install.InstallError(Exception)`
  - `ap.install.read_version(folder: Path) -> str`, which returns a dotted version like `"0.6.8"`. It must import nothing from Archipelago, because the UI calls it.
  - `settings.AppSettings` fields: `last_address: str = ""`, `last_name: str = ""`, `archipelago_dir: str = ""`, `players_dir: str = ""`, `approved_versions: dict[str, str]` (version → sha256, default empty).
  - `settings.players_path(s: AppSettings) -> Path`: `Path(s.players_dir)` if set, else `Path(s.archipelago_dir) / "Players"`.

- [ ] **Step 1: Write failing tests** in `tests/test_install.py`:
  - `test_manifest_version`: a folder holding `manifest.json` = `{"buildtime": "x", "hashes": {}, "version": [0, 6, 8]}` → `"0.6.8"`.
  - `test_source_checkout_version`: no manifest, `Utils.py` containing `__version__ = "0.6.9"` → `"0.6.9"`.
  - `test_not_an_install`: an empty folder raises `InstallError`, and `"doesn't look like an Archipelago install"` is in the message.
  - `test_bad_manifest`: `version` is `"0.6.8"` (a string) or the JSON is corrupt → `InstallError`.

  In `tests/test_settings.py`:
  - Replace `worlds_dirs` assertions.
  - `approved_versions` round-trips.
  - A non-dict `approved_versions`, or one with non-str values, falls back to `{}` with a warning.
  - An old file with `worlds_dirs` loads without error and ignores it.
  - `players_path` covers both branches.
- [ ] **Step 2: Run** `uv run pytest tests/test_install.py tests/test_settings.py -v`. Expected: FAIL (module missing, fields missing).
- [ ] **Step 3: Implement** `read_version` and the settings changes.
  - Version from `Utils.py`: use the regex `^__version__\s*=\s*["']([^"']+)["']` (multiline).
  - Generalize `settings.load` field validation by the field's default type: `list` / `dict[str, str]` / `str`.
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit** `feat: settings point at the Archipelago folder; read its version`.

### Task 2: Version-matched download with approval; activate against the user's folder

**Files:**
- Modify: `src/multiverse_tracker/ap/bootstrap.py`, `src/multiverse_tracker/ap/runtime.py` (keep only `bootstrap_engine`, and move it to `ap/bootstrap.py` if `runtime.py` ends up empty), `tests/conftest.py`, `tests/ap_process.py`, `tools/typecheck.py`, `tools/parity.py` (call sites only)
- Test: `tests/test_bootstrap.py`

**Interfaces:**
- Consumes: `read_version`, `AppSettings`, `players_path` (Task 1).
- Produces:
  - `APPROVED: dict[str, str] = {"0.6.8": "2e957e6cd466d311a3db05f71d4a7525c71858ddfe0eebb7465380a1fa80c3ff"}`
  - `class UnapprovedVersion(BootstrapError)` with attributes `version: str` and `sha256: str`.
  - `ensure_archipelago(data: Path, version: str, approved: Mapping[str, str], fetch=download) -> Path`. It returns `data / f"archipelago-{version}"`. The URL is `https://github.com/ArchipelagoMW/Archipelago/archive/refs/tags/{version}.tar.gz`.
    - If `version in approved` and the hash differs → `BootstrapError` (mismatch).
    - If `version not in approved` → `UnapprovedVersion(version, sha)`, with nothing extracted.
    - An existing target dir is returned without fetching.
  - `activate(ap: Path, data: Path, archipelago_dir: Path) -> None`. It sets `Utils.user_path.cached_path = str(archipelago_dir)`, `Utils.home_path.cached_path = str(data)` and `local_path` to `ap`. Keep `skip_autosave = True`. AP then loads `<archipelago_dir>/worlds` itself (`worlds/__init__.py:21`).
  - `bootstrap_engine(players_dir: Path | None = None) -> LogicEngine`. It reads settings, calls `read_version`, then `ensure_archipelago(data, version, APPROVED | settings.approved_versions)`, then `activate`. It returns `LogicEngine(players_dir or players_path(settings))` and raises `InstallError` / `UnapprovedVersion` / `BootstrapError` unchanged.
- Delete: `sync_worlds`, `_pack_world_folder`, `missing_worlds_message`, `_unchanged`, `_MANIFEST`, `BotRuntime`/`RuntimeFactory`/`stock_runtime`/`RuntimeConfig` and the observation dataclasses (their only users are deleted in Task 8; if anything still imports them now, delete those imports in Task 8 instead and leave these until then).

- [ ] **Step 1: Rework the test fixtures** in `tests/conftest.py`:
  - **`ap_folder` (session scope):** a tmp "Archipelago folder" containing:
    - `manifest.json` with `version: [0, 6, 8]`;
    - `worlds/` holding each `tests/fixtures/worlds/*` folder zipped into `<name>.apworld`. Move the deterministic zip code from `_pack_world_folder` into a test helper, because AP only imports folder worlds from its own tree;
    - `Players/` copied from `tests/fixtures/players`;
    - `host.yaml` containing `# sentinel`.
  - **`ap_home`:** writes `settings.json` with `archipelago_dir` set to `ap_folder`.
  - **`activated`:** calls `activate(ensure_archipelago(home, "0.6.8", APPROVED), home, ap_folder)`.
  - **`tests/ap_process.py`:** reads `archipelago_dir` from the settings file the same way.
- [ ] **Step 2: Write failing tests** in `tests/test_bootstrap.py`. Delete all `test_sync_*`.
  - `test_unknown_version_reports_hash_and_extracts_nothing`: `fetch` writes a small tarball. `ensure_archipelago(tmp, "9.9.9", {})` raises `UnapprovedVersion` with `.version == "9.9.9"` and `.sha256 ==` that file's sha. `not (tmp / "archipelago-9.9.9").exists()`.
  - `test_approved_unknown_version_extracts`: the same tarball with `{"9.9.9": sha}` returns a dir containing the tarball's files.
  - `test_rejects_hash_mismatch`: keep it, with the new signature.
  - `test_worlds_load_from_archipelago_folder(activated)`: `"MVT Test World" in AutoWorldRegister.world_types`.
  - `test_user_folder_untouched(activated, ap_folder)` (**Review Focus 1**):
    1. Snapshot `{path: mtime}` of `ap_folder` before `LogicEngine(ap_folder / "Players").prepare()`.
    2. Snapshot again after.
    3. They're equal, and `host.yaml` still reads `# sentinel`.
- [ ] **Step 3: Run** `uv run pytest tests/test_bootstrap.py -v`. Expected: FAIL.
- [ ] **Step 4: Implement** the interfaces above. Update `tools/typecheck.py` to call `ensure_archipelago(cache, AP_VERSION, APPROVED)`. Keep `AP_VERSION = "0.6.8"` as the typecheck pin only.
- [ ] **Step 5: Run** the full suite. Expected: PASS, apart from bot/observer tests that Task 8 deletes. If those fail only because of the removed `sync_worlds` fixture, delete those test files now and note it in the commit.
- [ ] **Step 6: Commit** `feat: download the installed Archipelago version, gated by an approved hash table`.

### Task 3: Settings dialog, first run, and version approval in the UI

**Files:**
- Modify: `src/multiverse_tracker/ui/settings_dialog.py`, `src/multiverse_tracker/ui/main_window.py`, `src/multiverse_tracker/ui/app.py`, `src/multiverse_tracker/session/__main__.py`, `src/multiverse_tracker/session/protocol.py`
- Test: `tests/ui/test_shell.py`, `tests/test_session.py`

**Interfaces:**
- Consumes: `read_version`, `InstallError` (Task 1); `bootstrap_engine`, `UnapprovedVersion` (Task 2).
- Produces:
  - `SettingsDialog(parent, archipelago_dir: str, players_dir: str)` with `.archipelago_dir() -> str` and `.players_dir() -> str` (blank means default). OK is refused, with the `InstallError` text shown inline under the field, while `read_version` fails. The players field's placeholder shows the default `<folder>/Players`.
  - `choose_folder` is unchanged.
  - Protocol: `UnapprovedVersion(version: str, sha256: str)`, sent from session to UI. Bootstrap `InstallError` is emitted as `Problem("archipelago_folder", str(e))`.
  - `MainWindow.ensure_configured() -> bool`. If `archipelago_dir` is empty or `read_version` fails, it opens Settings modally. It returns False if the user cancels; `app.run` then exits without starting the host.

- [ ] **Step 1: Write failing tests:**
  - `test_settings_dialog_validates_folder` (monkeypatch `choose_folder`):
    1. Pick an empty dir; accepting leaves the dialog open and shows the error label.
    2. Pick a dir with a valid `manifest.json`; accept closes it, and `.archipelago_dir()` returns that path.
    3. A blank players field gives `""`.
  - `test_first_run_opens_settings`: `MainWindow` with an empty settings file. Monkeypatch `SettingsDialog.exec` to record that it was called and return 0. `ensure_configured()` returns False and the host was never started.
  - `test_unapproved_version_prompt`: emit `p.UnapprovedVersion("9.9.9", "ab"*32)` from the fake host with `QMessageBox.question` monkeypatched to Yes. Settings now has `approved_versions["9.9.9"]` and the host was restarted. With No, nothing is saved and the status bar names the version.
  - In `tests/test_session.py`: a session whose settings name a version with no approval emits `UnapprovedVersion` before any `Status("connected")`. Use a fetch stub via an env var or monkeypatched `download`, following the existing session fixture patterns.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - Replace the world-folder list in `SettingsDialog` with the single Archipelago folder row.
  - Write the UnapprovedVersion prompt. Title: `Unrecognized Archipelago version`. Body:
    > `Archipelago {version} isn't in this tracker's list of verified downloads. Its source archive from GitHub has SHA-256 {sha256}. Only continue if you trust that release.`
    Buttons: Yes / No.
  - On Yes: save, then `host.stop(); host.start()`.
- [ ] **Step 4: Run** the tests. Expected: PASS.
- [ ] **Step 5: Commit** `feat: first-run Archipelago folder setup and version approval prompt`.

### Task 4: Three plain connection fields

**Files:**
- Delete: `src/multiverse_tracker/address.py`, `tests/test_address.py`
- Modify: `src/multiverse_tracker/ui/connection_bar.py`, `src/multiverse_tracker/ui/main_window.py`, `src/multiverse_tracker/cli.py`, `src/multiverse_tracker/session/client.py`, `src/multiverse_tracker/session/protocol.py`, `src/multiverse_tracker/ui/app.py`
- Test: `tests/ui/test_shell.py`, `tests/test_session_client.py`, `tests/test_session.py`

**Interfaces:**
- Produces:
  - `ConnectionBar` with `.address`, `.name` and `.password` (EchoMode.Password) `QLineEdit`s. It has the signal `connect_requested = Signal(str, str, str)` (address, name, password), and no validation beyond non-empty address and name.
  - `p.Connect(address, name, password)` is unchanged.
  - Delete `PasswordRequired` and `SubmitPassword`. If the server asks for a password and none was given, the session emits `Problem("password", "This room needs a password. Enter it and connect again.")` and disconnects.
  - `last_address` and `last_name` are saved. The password never is.

- [ ] **Step 1: Update tests:**
  - Replace `test_paste_and_connect` / `test_single_character_not_normalized` with `test_fields_are_sent_verbatim`. Address `" Archipelago.gg:38281 "`, name `"Alice "` and password `"p@ss"` are emitted exactly as typed.
  - `test_password_required_without_password` (session): connecting to the local server started with a password and given `password=""` yields that `Problem`.
  - Delete tests for the PasswordRequired dialog flow and address normalization.
  - CLI: `multiverse-tracker archipelago://Alice:pw@host:1234` still gives (`host:1234`, `Alice`, `pw`). A bare `host:1234` passes through unchanged.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.** Remove every `normalize` call, including `client.py` `connect_to` and `Connected`. `connect_to` uses the address as given. The CLI keeps the `archipelago://` URL parsing with `urlsplit`, producing `f"{hostname}:{port}"`.
- [ ] **Step 4: Run** the full suite. Expected: PASS.
- [ ] **Step 5: Commit** `refactor: three plain connection fields; drop address normalization`.

### Task 5: WebHost client (room URLs and tracker API)

**Files:**
- Create: `src/multiverse_tracker/webhost.py` (pure Python: no Qt, no AP; stdlib `urllib`)
- Test: `tests/test_webhost.py`

**Interfaces:**
- Produces:
  - `RoomRef(base: str, room_id: str)` (frozen dataclass). `base` is `"https://archipelago.gg"`.
  - `parse_room_url(text: str) -> RoomRef | None`. It matches `^(https?://[^/\s]+)/room/([A-Za-z0-9_-]+)/?$` after `strip()`, and returns None for everything else, including `host:port`.
  - `Room(address: str, tracker: str, players: list[tuple[str, str]])`, where `address = f"{hostname}:{last_port}"`.
  - `type Get = Callable[[str], bytes]`. `http_get(url) -> bytes` uses a 15 s timeout and the User-Agent `multiverse-tracker`.
  - `class WebHostError(Exception)`.
  - `resolve_room(ref: RoomRef, get: Get = http_get, sleep: Callable[[float], None] = time.sleep, attempts: int = 10) -> Room`:
    1. GET `{base}/room/{id}`, which wakes the room.
    2. GET `{base}/api/room_status/{id}` until `last_port` is a nonzero int, sleeping 1 s between tries.
    3. After `attempts` tries, raise `WebHostError("The room didn't start; try again in a minute.")`. A 404 raises `WebHostError("Room not found.")`.
  - `PlayerProgress(checked: frozenset[int], received: list[ReceivedItem], last_check: datetime | None)`.
    - `received` is built from `[item, location, player, flags]` lists.
    - `last_check` comes from `activity_timers` RFC 1123 strings via `email.utils.parsedate_to_datetime`.
  - `fetch_progress(base: str, tracker: str, get: Get = http_get) -> dict[int, PlayerProgress]`, keyed by slot number, team 0 only.
  - `fetch_totals(base: str, tracker: str, get: Get = http_get) -> dict[int, int]`: `player_locations_total` from `/api/static_tracker/<id>`.

- [ ] **Step 1: Write failing tests**, using recorded-shape JSON in the test file and a fake `get` keyed by URL:
  - `parse_room_url` accepts `https://archipelago.gg/room/AbC-_1`. It rejects `archipelago.gg:38281`, `https://archipelago.gg/tracker/x` and `""`.
  - `test_resolve_waits_for_port` (**Review Focus 2**): room_status returns `last_port: 0` twice, then `38281`. The address is `archipelago.gg:38281`, `sleep` was called twice, and the room page was fetched first.
  - `test_resolve_gives_up`: always 0 → `WebHostError`, never an address ending `:0`.
  - `test_resolve_404`: the fake `get` raises `urllib.error.HTTPError` 404 → `WebHostError("Room not found.")`.
  - `test_fetch_progress_parses`:
    - Two players.
    - Player 1 has `items: [[1001, 5, 2, 1]]`, `locations: [5, 6]` and `time: "Sat, 07 Nov 2026 12:00:00 GMT"`.
    - Player 2 has `time: null`.
    - Expect the corresponding `PlayerProgress` values, with an aware `datetime` for player 1 and None for player 2.
  - `test_fetch_totals`.
- [ ] **Step 2: Run** `uv run pytest tests/test_webhost.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement.** Move `ReceivedItem` import from `engine.snapshot`; it's AP-free.
- [ ] **Step 4: Run** the tests. Expected: PASS.
- [ ] **Step 5: Commit** `feat: WebHost room resolution and tracker API client`.

### Task 6: Engine support for other players

**Files:**
- Modify: `src/multiverse_tracker/engine/logic.py`
- Test: `tests/test_engine.py`

**Interfaces:**
- Produces:
  - `load_slot(..., server_locations: AbstractSet[int] | None, ...)`. `None` skips the local/server location comparison, because the tracker API doesn't list unchecked locations.
  - `LogicEngine.location_ids(slot_name: str) -> frozenset[int]`: the loaded world's location addresses, excluding events.
  - `LogicEngine.options_summary(slot_name: str) -> str`: one `name: value` line per option in `world.options_dataclass.type_hints`, using `option.current_option_name` when present and `str(option.value)` otherwise. For tooltips.
  - `LogicEngine.yaml_names() -> list[str]`: the names in the launch, the same as `slot_names()`. Rename the call sites and delete `slot_names()` if nothing else needs it.
  - `LogicEngine.yaml_path(name: str) -> Path | None`.
  - `LogicEngine.assign(slot_name: str, yaml_name: str) -> None`: the next `load_slot(slot_name, ...)` uses the launch entry for `yaml_name`, and the game must still match. `assign(slot, slot)` clears an assignment.

- [ ] **Step 1: Write failing tests** with the `engine` fixture and Alice/Bob:
  - `test_load_without_server_locations`: `load_slot("Alice", game, {}, None).problem is None`, and `location_ids("Alice")` equals the world's non-event addresses.
  - `test_options_summary_lists_options`: contains `"progression_balancing:"`.
  - `test_assign_uses_other_yaml`:
    1. `assign("Alice", "Bob")`, then load `"Alice"`.
    2. Its `options_summary` equals Bob's.
    3. `yaml_path("Bob").name == "bob.yaml"`.
- [ ] **Step 2: Run** `uv run pytest tests/test_engine.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement.** Assignment is a `dict[str, str]` consulted in `_load_from_yaml` when looking up `launch.world_name_lookup`.
- [ ] **Step 4: Run** the tests. Expected: PASS.
- [ ] **Step 5: Commit** `feat: engine loads other players without server location lists`.

### Task 7: Session-side Players monitor, admin detection, hint next best

**Files:**
- Create: `src/multiverse_tracker/session/players.py`
- Move: `src/multiverse_tracker/bot/ranking.py` → `src/multiverse_tracker/engine/ranking.py` (with its test → `tests/test_ranking.py`)
- Modify: `src/multiverse_tracker/session/client.py`, `src/multiverse_tracker/session/protocol.py`, `src/multiverse_tracker/ap/logic.py`, `src/multiverse_tracker/session/seed_store.py`
- Test: `tests/test_players.py` (unit, with a fake engine and get), `tests/test_session.py` (one integration test against the local server)

**Interfaces:**
- Consumes: `parse_room_url`, `resolve_room`, `fetch_progress`, `fetch_totals`, `WebHostError` (Task 5); `location_ids`, `options_summary`, `assign`, `yaml_names`, `yaml_path` (Task 6); `ranking.rank` (moved).
- Produces, protocol (session → UI):
  - `Players(rows: list[dict], status: str, yaml_names: list[str])`. Row keys:
    - `slot: int`, `name: str`, `game: str`, `yaml: str` (path), `options: str`;
    - `in_logic: int`, `glitched: int`, `checked: int`, `total: int`;
    - `last_check: float | None` (unix seconds), `state: "BK" | "Going" | "Goal"`, `assigned: str` (yaml name).
    - `status` is `""` when fine, or one human sentence, e.g. `"Connect with a room URL to see other players."` or `"Tracker unavailable (HTTP 503); retrying."`.
  - `AdminState(admin: bool)`.
- Produces, protocol (UI → session):
  - `HintNextBest(slot: str)`.
  - `AssignYaml(slot: str, yaml_name: str)`.
- Produces, `session/players.py`:
  - `PlayersMonitor(client: SessionClient, logic: LogicService, get: Get = http_get, interval: float = 65.0)`, with `start(room: RoomRef | None)`, `stop()`, `on_hints(slot: int, hints: list[dict])`, `async hint_next_best(slot_name: str) -> str | None` (returns the `!admin` command it sent, or None) and `async assign(slot_name, yaml_name)`.
  - `hint_command(player: str, item_id: int) -> str` (moved from `bot/admin.py`, unchanged).
- `SessionClient` changes:
  - `connect_to` checks `parse_room_url(address)`. If it's a room URL, it runs `resolve_room` in `asyncio.to_thread`, connects to `room.address`, and hands the `RoomRef` and tracker id to the monitor. On `WebHostError` it emits `Status("error", str(e))`.
  - **On `Connected`:**
    - `Get` `_read_slot_data_{n}` for each matched slot `n`.
    - `set_notify` on `_read_hints_{team}_{n}` and `_read_client_status_{team}_{n}` for each.
    - A matched slot is a `slot_info` entry of type player whose name is in `engine.yaml_names()` or is assigned.
  - **Admin flag:** `on_print_json`/`on_print` text starting `"Login successful"` → `AdminState(True)`, and text starting `"You must first login"` → `AdminState(False)`. Connect, disconnect and connection loss → `AdminState(False)`.
- Evaluation per matched slot, on the logic worker:
  - `missing = location_ids − checked`.
  - Evaluate with `count_excluded=False`.
  - `in_logic` = entries in `default` + `hinted`; `glitched` = entries in `glitched` + `hinted_glitched`.
  - `state` = `"Goal"` if live client status == 30 (`ClientStatus.CLIENT_GOAL`), else `"BK"` if `in_logic == 0`, else `"Going"`.
  - Other players' found-entrance datastore keys are not applied. This is a deliberate simplification: those worlds track entrances approximately.
- Hint next best:
  - `open = {item ids of not-found hints where receiving_player == slot} ∪ pending[slot]`.
  - `best = first rank(...) entry with unlock > 0`.
  - If there is one: add it to `pending[slot]`, send `hint_command(name, best.item_id)` as a `Say`, and return it.
  - Else: emit `Printed("No item would unlock new checks for {name}.")` and return None.
  - `pending[slot]` drops an item once `on_hints` shows a hint for it, and clears on connection reset.
- Assignments persist per seed in `SeedStore` (add `assignments: dict[str, str]` to `SeedData`).

- [ ] **Step 1: Write failing unit tests** in `tests/test_players.py`. Use a fake logic service returning canned snapshots and a fake `get`.
  - `test_rows_only_for_slots_with_yaml_and_room_slot` (**Review Focus 3**): room slots Alice/Bob/Carol and YAMLs Alice/Bob/Dave → rows Alice and Bob only. Carol's lack of a YAML doesn't block Bob.
  - `test_counts_and_state`:
    - entries 2 `default` + 1 `hinted` + 3 `excluded` + 1 `glitched` + 1 `excluded_glitched` → `in_logic == 3`, `glitched == 1`, `"Going"`;
    - zero default/hinted → `"BK"`;
    - client status 30 → `"Goal"`.
  - `test_tracker_failure_keeps_rows` (**Review Focus 4**):
    1. The first poll succeeds.
    2. The second poll's `get` raises `HTTPError` 503. Rows are unchanged and `status` mentions `503`.
    3. A third failure emits no new `Printed`.
    4. Success clears `status`.
  - `test_hint_next_best_no_duplicate` (**Review Focus 5**): two `hint_next_best("Alice")` calls before any hint update send two different item ids. After `on_hints` includes the first item, it is no longer pending.
  - `test_hint_next_best_nothing_unlocks`: returns None and prints the sentence.
  - `test_admin_detection`: feed `on_print_json` `"Login successful. You can now issue server side commands."` → `AdminState(True)`. `"You must first login using !admin login [password]"` → `AdminState(False)`.
  - `test_plain_address_status`: `start(None)` emits `Players([], "Connect with a room URL to see other players.")`.
- [ ] **Step 2: Write one integration test** in `tests/test_session.py`. Use the existing `local_server` fixture, plus a fake `get` served through a small `http.server` thread or an injected env var pointing `http_get` at a local stub. Connect, receive `Players` with rows for Alice and Bob, `!admin login testpass` → `AdminState(True)`, then `HintNextBest("Alice")` → the console receives the server's hint `Printed`.
- [ ] **Step 3: Run** `uv run pytest tests/test_players.py tests/test_session.py -v`. Expected: FAIL.
- [ ] **Step 4: Implement.** Polling is an `asyncio` task that sleeps `interval` and runs fetches in `asyncio.to_thread`. Fetch totals once per connection. Evaluate dirty slots on the existing `LogicRunner`.
- [ ] **Step 5: Run** the tests. Expected: PASS.
- [ ] **Step 6: Commit** `feat: Players monitor fed by the WebHost tracker, with manual admin hints`.

### Task 8: Players pane; delete the bot

**Files:**
- Create: `src/multiverse_tracker/ui/players_pane.py`
- Delete:
  - `src/multiverse_tracker/bot/` (whole package)
  - `src/multiverse_tracker/ap/stock.py`, `src/multiverse_tracker/ap/observer.py`
  - `src/multiverse_tracker/ui/bot_pane.py`, `src/multiverse_tracker/ui/routing.py` (if all it does is choose session vs bot)
  - `BotHost` in `ui/session_host.py`
  - every `Bot*` message in `session/protocol.py`
  - `tests/bot/`, `tests/ui/test_bot_pane.py`
  - the bot parts of `tests/ui/test_end_to_end.py`, `tests/test_runtime.py` and `tests/test_boundaries.py::test_bot_does_not_import_qt_or_archipelago_before_bootstrap`
- Modify: `src/multiverse_tracker/ui/main_window.py`
- Test: `tests/ui/test_players_pane.py`, `tests/ui/test_end_to_end.py`

**Interfaces:**
- Consumes: `Players`, `AdminState`, `HintNextBest`, `AssignYaml` (Task 7).
- Produces: `PlayersPane(QWidget)` with `apply(msg: p.Players | p.AdminState)`, and the signals `hint_requested = Signal(str)`, `assign_requested = Signal(str, str)` and `login_requested = Signal(str)`.
  - **Table columns:** Slot, Game, State, In logic, Glitched, Checked (`"n / total"`), Last check (relative: `"just now"`, `"N min ago"`, `"N h ago"`, re-rendered every 30 s by a `QTimer`), plus a button column.
  - **Sort:** BK first, then the oldest `last_check` first (None counts as oldest), and Goal rows at the bottom, dimmed.
  - **Status label** shows `msg.status`.
  - **Admin row:** a password `QLineEdit` and a "Log in" button above the table. Log in emits `login_requested(password)`. MainWindow sends `p.Input("!admin login " + password)` and clears the field.
  - **Hint buttons** are visible only while admin is True.
  - **Tooltip:** `f"{name} · YAML: {yaml}\n{options}"`.
  - **Context menu:** "Assign YAML" submenu listing `Players.yaml_names`. Choosing one emits `assign_requested(slot_name, yaml_name)`.
- The dock is named "Players" and visible by default. Bump `STATE_VERSION` to 3 so old saved layouts holding "Bot" are discarded.

- [ ] **Step 1: Write failing tests** in `tests/ui/test_players_pane.py`:
  - `test_sort_and_dim`: rows Going (1 min ago), BK (40 min), BK (10 min) and Goal → order BK40, BK10, Going, Goal.
  - `test_hint_buttons_follow_admin`: hidden by default, visible after `AdminState(True)`, hidden after `AdminState(False)`. Clicking one emits `hint_requested("Bob")`.
  - `test_login_sends_and_clears`.
  - `test_assign_menu_emits`.
  - `test_status_line`.
- [ ] **Step 2: Update** `tests/ui/test_end_to_end.py` to the single-process flow. Connect, then type `!admin login testpass` in the Console; the Players pane shows the hint buttons.
- [ ] **Step 3: Run** `QT_QPA_PLATFORM=offscreen uv run pytest tests/ui -v`. Expected: FAIL.
- [ ] **Step 4: Implement the pane, wire MainWindow, and delete the files listed.**
  - Console input always goes to the session.
  - Update `tests/test_boundaries.py` module lists.
  - `grep -rn "bot\b\|BotHost\|stock_runtime\|observer" src tests` should return only unrelated hits.
- [ ] **Step 5: Run** the full suite and lint. Expected: PASS, clean.
- [ ] **Step 6: Commit** `feat: Players tab replaces the bot; delete the bot process and pass policy`.

### Task 9: Hints and Checks: movable-column sort and fuzzy filter

**Files:**
- Modify: `src/multiverse_tracker/ui/models.py`, `src/multiverse_tracker/ui/hints_pane.py`, `src/multiverse_tracker/ui/checks_pane.py`, `src/multiverse_tracker/ui/main_window.py` (state save/restore of `checks_sort` goes away)
- Test: `tests/ui/test_panes.py`

**Interfaces:**
- Produces, on `RowsModel`:
  - `sort_value(row: Row, column: int) -> Any`: overridable; default `row.get(key, "")`.
  - `set_tiebreak(order: list[int]) -> None`: logical column indexes in visual order.
  - `set_filter(query: str) -> None`.
  - The sort key is `(sort_value(clicked), *(sort_value(c) for c in tiebreak if c != clicked))`. Only the clicked column is reversed for descending: sort by the tie-break tuple ascending first, then stable-sort by the clicked column with `reverse`.
  - `rows` holds the visible rows. The full set is kept separately.
  - A row matches the filter when `fuzzy.match(query, [" ".join(str(display) for each column)], limit=1)` is non-empty. An empty query shows everything.
- `table(model)` makes the header movable (`setSectionsMovable(True)`) and connects `sectionMoved` to `model.set_tiebreak`. Each pane gets a `QLineEdit` filter (placeholder `"Filter"`) above its table.
- Hints:
  - Columns in order Finder, Recipient, Priority, Logic, Location, Item. Adjust `HintModel`'s editable column index, currently hard-coded 5.
  - Priority `sort_value` ranks by meaning: Priority(30)=0, Unspecified(0)=1, No priority(10)=2, Avoid(20)=3, Found(40)=4.
- Checks:
  - Remove the sort combo.
  - Group `sort_value` is `LocationGroup(row["group"]).rank`.
  - The default sort is the Group column, ascending.

- [ ] **Step 1: Write failing tests:**
  - `test_tiebreak_follows_visual_order`: rows tied on the clicked column order by the next visual column. After `header.moveSection`, they order by the new next column.
  - `test_descending_only_flips_clicked_column`.
  - `test_priority_sorts_by_meaning`.
  - `test_filter_fuzzy_across_columns`: `"bob lant"` keeps a row with finder Bob and item Lantern, and drops the others. Clearing restores them, still in sort order.
  - `test_checks_group_rank_order`: `default` before `hinted` before `excluded` regardless of names.
- [ ] **Step 2: Run** `QT_QPA_PLATFORM=offscreen uv run pytest tests/ui/test_panes.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the full suite and lint. Expected: PASS, clean.
- [ ] **Step 5: Commit** `feat: multi-key sorting by column order and fuzzy filter in Hints and Checks`.

### Task 10: Docs and leftovers

**Files:**
- Delete or rewrite: `docs/runtime-architecture.md`, `docs/hosting-the-bot.md`, `docs/manual-verification.md`
- Modify: `README.md`
- Decide: `tools/parity.py`, `tools/typecheck.py`, `session/seed_store.py` (still used by Task 7 for ignored/manual/assignments, so keep it)

- [ ] **Step 1:** Delete `docs/hosting-the-bot.md`. Rewrite `docs/runtime-architecture.md` as about 30 lines: UI ↔ session process, the WebHost data flow, version approval, and what lives where.
- [ ] **Step 2:** Rewrite `docs/manual-verification.md` for the new flow:
  - first run with a real Archipelago folder (Linux AppImage data dir, plus a Windows install);
  - an unknown-version prompt;
  - a room URL against archipelago.gg (cold and warm room);
  - Players rows/BK/last check;
  - admin login via the field and via the Console;
  - hint next best (twice quickly);
  - Assign YAML;
  - Hints/Checks column drag and filter.
- [ ] **Step 3:** Run `tools/typecheck.py` and `tools/parity.py --help`. Keep the tools that still run against the new signatures. Delete `parity.py` if it depended on the bot or `sync_worlds` in ways that no longer apply. `README.md`: replace the setup section with "point at your Archipelago folder, paste a room URL".
- [ ] **Step 4:** Run the full suite, lint and `uv run python tools/typecheck.py`. Expected: PASS, clean.
- [ ] **Step 5: Commit** `docs: describe the simplified tracker`.
