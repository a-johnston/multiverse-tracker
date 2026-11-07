# Multiverse Tracker: Design

Status: draft for review, 2026-11-05.
Upstream studied: FarisTheAncient/Archipelago, `tracker` branch, commit `d923c75` (UT v0.3.8, Archipelago 0.6.9). Upstream findings come from reading the code. Nothing has been run against a live server yet.

Decisions marked **(owner)** came from the project owner. Those marked **(my call)** are the designer's and can be challenged. Everything else follows from those or from upstream's behavior.

## 1. Intent

Universal Tracker (UT) is useful for two reasons: it shows what is in logic, and it is a simple way into a running Archipelago game. Its code and its Kivy UI make it unpleasant to use and hard to change.

Multiverse Tracker is a full alternative, not a fork. It has two front ends over one logic engine:

- **A desktop tracker** that keeps UT's console, hint tracker and check tracker, without its UX problems.
- **A BK hint bot** that a game's host runs, either from a Bot tab in the desktop app or headless. It gives a free hint to a player who is genuinely stuck.

## 2. Goals

### Desktop tracker (owner)

1. Remember the last used address and the last used slot name, and default to both.
2. No Kivy resize slowdown ([kivy#9106](https://github.com/kivy/kivy/issues/9106)).
3. Pasting works in the address field and input is normalized (section 6.2).
4. Installs as a local tool with `uv tool install`, with no Archipelago launcher involved.
5. Panes can be dragged, split and resized, and the layout persists between launches. First launch shows one pane with tabs for Checks, Hints and Console (mockup option C).
6. An fzf-style fuzzy matcher replaces today's completion. `greg` must find "Greg the Green Rupee" without a trailing space.

### BK hints (owner)

7. A player at or below a threshold of in-logic checks automatically receives a free hint for the most useful item, as chosen by scanning logic.
8. Cooldown and hysteresis stop a player earning repeated hints by moving between 0 and 1 available checks.
9. The feature is opt-in through the host's setup, and works for games generated locally and hosted on archipelago.gg.
10. The host can run and command the bot from a tab in the desktop app, with their normal window and console open, and can also run it headless (owner).
11. BK defaults are plain constants in one module, easy to find and change. No configuration layer for them (owner).

### Engineering

12. Logic results match UT for the same seed and items, validated after the initial build (section 9).
13. Logic, networking, policy and UI are separate and testable without a GUI or a live room.

## 3. Non-goals

- Map, item and entrance tabs (owner: unused, and an item tracker already exists in-game). The poptracker pack loader, `UTMapTabData` and `tracker_addons` go with them.
- Using this tracker as the integrated tracker tab inside other games' clients.
- A frozen installer for non-developers.
- Running any server. Patched servers are out of scope.
- A richer "why is this in logic" view. A later pass can add it, along with other small UX work. A right-click "Explain" that reuses the existing explain hooks is welcome if it costs almost nothing.

## 4. Anti-goals

These would count as failure even if everything else worked:

- The BK bot requires a patched server, or requires other players to install anything.
- The UI freezes during generation or logic updates.
- The BK bot wakes sleeping rooms or otherwise keeps them alive artificially.
- The admin password appears in logs, chat or published state.
- The UI ever shows contents of locations that the player hasn't been told about.
- `disable_ut` or race mode is ignored.

## 5. Architecture

```
 Desktop UI (PySide6)                     `bot` command (no Qt import)
   |  JSON messages     |  JSON messages        |
   v                    v                       v
 Session process      Bot process  <-- same code --> Bot process
 +----------------------------------------------------------+
 | net:    one CommonContext per slot                       |
 | logic:  generation, CollectionState, snapshot            |
 | policy: BK state machine, admin session (bot only)       |
 +----------------------------------------------------------+
   |
   v
 Pinned Archipelago source + apworlds
```

Started from the Bot tab, the bot is a child process of the desktop app, so its generation and logic for every slot can't slow the host's own tracker. Started with the `bot` command, the same code runs with no UI.

**Constraints from upstream.** "In logic" comes from running each apworld's real generation and rule code, so the engine has to embed Archipelago's Python modules. Those modules are top-level with no package metadata, and need Python 3.12 or 3.13. `Generate` and `CommonClient` call `ModuleUpdate.update()` on import, which can install requirements at runtime, so we set `SKIP_REQUIREMENTS_UPDATE=1`. `CommonClient` only imports Kivy inside its GUI methods, so it can be used without Kivy installed.

**Decisions.**

- **UI: PySide6 (my call).** `QDockWidget` provides tab dragging, splitting, resizing and saved layouts. Moving off Kivy removes #9106. Paste must be verified on Linux; the cause in Kivy was never identified.
- **The UI runs apart from the engine (my call).** Slow generation or a crashing apworld must not take down the window. The UI process doesn't import Archipelago. It exchanges JSON messages with the session process, and restarts that process with a clear error if it dies.
- **The event loop stays responsive during generation.** Otherwise websocket pings time out. Running logic on a dedicated worker thread is the suggested approach, and the builder may use a process instead if a thread proves inadequate.
- **Engine API with no globals.** Roughly `evaluate(slot, items, missing_locations) -> Snapshot`, returning typed data with location ids, names, regions and groups. Upstream's `TrackerCore` stores a single player's state and pushes Kivy markup strings into callbacks, so port the algorithm (MIT, keep attribution) rather than the class. The bot needs many slots in one process.

### UT compatibility

Keep these hooks working, because apworlds rely on them (15 bundled worlds use at least one):

- On the multiworld: `generation_is_fake`, `re_gen_passthrough`, `enforce_deferred_connections`.
- On the world: `interpret_slot_data`, `ut_can_gen_without_yaml`, `disable_ut`, `glitches_item_name`, `location_id_to_alias`, `custom_ut_sort`, `found_entrances_datastorage_key`, `reconnect_found_entrances`, and the `explain_*` / `get_logical_path` hooks.
- TUNIC and Jak and Daxter reference `worlds.tracker`, but no shim is needed: Jak's import is guarded by `try`, and TUNIC's is function-local in its launcher.

Ignore map-only hooks such as `tracker_world` and `ut_map_page_hidden_locations`.

## 6. Desktop tracker

### 6.1 Connection bar

Address field, name field, Connect/Disconnect button. Name and address are saved separately because archipelago.gg ports change between rooms. Enter connects. Command-line use: `multiverse-tracker [archipelago://name:pass@host:port]`, plus `--name` and `--password`. A password prompt appears when the server asks for one.

### 6.2 Address normalization (owner, with my additions)

The default host is `archipelago.gg`. Input is normalized on paste and on connect:

| Input | Result |
|---|---|
| `57814` | `archipelago.gg:57814` |
| `57814'` | `archipelago.gg:57814` |
| `:57814` | `archipelago.gg:57814` |
| `archipelago.gg:57814` | unchanged |
| `/connect archipelago.gg:57814` | `archipelago.gg:57814` |
| `localhost:38281` | unchanged (my call: other hosts remain possible) |
| `abc` or `99999` | no valid port; show an inline error, don't connect |

### 6.3 Panes

All are dockable, and tabs can be dragged to split them.

- **Status strip:** checks found/total, in logic, glitched, hinted, go mode, and BK hint status when a bot publishes it (section 7.6).
- **Checks:** in-logic locations, using UT's groups, colors and sort settings (hinted, excluded, glitched, unconnected). Right-click ignores a location.
- **Hints:** a sortable table including whether each hint is in logic, with priority editing through `UpdateHint`. Upstream recovers location ids by slicing color markup out of display strings; hold real ids in the data instead.
- **Console:** colored server messages from the JSON parts, plus the command line.

- **Bot (hidden until the host enables it):** see section 7.9.

**Commands to keep:** the standard `CommonClient` commands, `!` server commands, and UT's `/ignore` family, `/manually_collect` family, inventory commands, `/explain`, `/explain_more`, `/get_logical_path`. Ignored locations and manual items persist per seed, team and slot, as upstream does.

### 6.4 Fuzzy matcher (owner)

Subsequence matching with fzf-like scoring that rewards word boundaries, consecutive characters and prefixes, is case-insensitive, and highlights matched characters. It is a pure function with no Qt dependency.

- Completes command names, `!hint` items and item groups, and `!hint_location` locations.
- The candidate list is the connected game's data package.
- Enter with a suggestion selected sends the exact name.
- Results must update fast enough to feel instant on the largest data packages.

## 7. BK hint bot

### 7.1 Why a host-run bot (owner confirmed the setup; route is my recommendation)

Stock servers have no client route to a free hint: `!hint` costs points, and `CreateHints` only covers your own locations or items whose location you already know. The admin `/hint` command costs no points and is reachable with the admin password. The owner's group has one player who generates the game, has all configs and has hosted bots before.

Rejected: other players' trackers hinting their own locations (requires them online and installed, and is honor-system), and a patched server (not possible on archipelago.gg).

### 7.2 Host setup

- In `host.yaml` on the generating machine, set `server_options.server_password`. It is stored in the multidata, and hosted rooms load embedded options. A locally generated upload therefore keeps it.
- Optionally set a high `hint_cost` to make BK hints effectively the only hints (owner's scenario).
- The password is entered in the Bot tab or, headless, passed by environment variable. If saved, it goes in a per-room file with mode 0600.

Ship a short host guide covering these and the YAML point in section 7.7.

### 7.3 Connections

One `CommonContext` per slot with tags `Tracker` and a bot-specific tag. Slot connections are needed because the server only sends a slot's received items to that slot. Consequences to document for hosts:

- A burst of join messages each time the bot starts.
- `on_client_joined` marks slots as connected, so a slot can look online when only the bot is attached. The server's status for that slot stays set while the bot is attached.

### 7.4 Stuck count

Computed by the bot from its own logic state, so a player's `/ignore` and `/manually_collect` can't affect it.

Count = missing locations reachable in normal logic, plus reachable unconnected entrances. Excludes glitched logic and, by default, excluded locations (my call; `count_excluded` setting).

### 7.5 Policy state machine (owner's concept; numbers are my starting defaults)

A slot is eligible only when all of these hold:

- it is not opted out or paused (section 7.9)
- the world doesn't set `disable_ut`
- race mode is off (`_read_race_mode`; the bot disables itself entirely)
- the slot hasn't reached its goal (`_read_client_status`)
- `has_beaten_game` is false for its current state
- the slot passed the safety check in section 7.7

Whether the player is connected is not a condition (owner, 2026-11-06). If a slot is stuck, a hint lets others fetch what it needs, and the player being there changes nothing about that. The Bot tab still shows best-effort presence for information: a non-bot `Join` adds one, a `Part` from a non-bot client removes one (never below zero), and a new check from that slot marks it present. Players already connected before the bot started read as "not seen" until they check something or rejoin.

States:

```
ARMED    -> STUCK    count <= threshold while eligible
STUCK    -> ARMED    count > threshold
STUCK    -> GRANT    stuck timer reached; timer only runs while eligible
GRANT    -> COOLDOWN hint confirmed
GRANT    -> STUCK    no hint possible; retry after the cooldown, nothing spent
COOLDOWN -> ARMED    cooldown elapsed AND re-arm condition met
```

Re-arm condition: since the last grant, the count reached `rearm_at`, or the player made `rearm_checks` new checks. A 0 → 1 → 0 cycle meets neither.

| Setting | Default |
|---|---|
| `threshold` | 0 |
| `stuck_minutes` | 10 |
| `cooldown_minutes` | 30 |
| `rearm_at` | 3 |
| `rearm_checks` | 5 |
| `max_hints_per_slot` | 10 |

These are plain constants in one module, grouped and commented so they're easy to find and edit (owner). The policy receives them as a value so tests can vary them, but there is no user-facing config layer. State is stored in a local file keyed by seed, team and slot, because any client can overwrite server data storage. Restarting the bot neither resets limits nor grants a hint early.

The machine takes the clock and counts as inputs, so it can be tested with no network or generation.

### 7.6 Choosing and delivering the hint

**Candidates (my call):** progression items in the slot's item pool, not yet received, without an open hint. Rank by:

1. **Immediate unlock:** new countable locations after collecting the item and sweeping.
2. **Necessity (for chains where nothing unlocks anything on its own):** with every other candidate collected, how many locations become unreachable without this item.
3. **Tie-break:** item name, so results are stable and testable.

The owner expects to revisit this if chains make picks look unintuitive. Keep the ranking isolated and log why an item was chosen.

**Delivery:** through the admin session (section 7.9), send `!admin /hint "<player>" <item>`.

- Every `!admin` command is echoed to chat, attributed to the admin connection's slot name. That's one visible line per hint, plus a masked login line when the session is established.
- Confirm by watching `_read_hints_{team}_{slot}`. If no hint arrives, try the next candidate, up to 3 times. Only count a confirmed hint against the cap.
- Item ids are safer than names for lookup; exact quoting of player names with spaces must be tested.

**Published status (display only):** data storage key `mvt_bk_{team}_{slot}` holds state, hints used, cap and next eligible time. The tracker shows it if present. The bot never reads it back.

### 7.7 Accuracy safety check

UT's known gap applies here: randomized YAML options can desync the local logic from the real game, and a desync could cause false BK readings. On connect, compare the generated world's locations with the server's for that slot. On a mismatch, disable BK hints for that slot and log it clearly. The host guide should say to use YAMLs with rolled options fixed, as UT's docs advise.

### 7.8 Room sleep

Hosted rooms shut down after a period with no activity (default 2 hours). Open connections don't count; checks do, and so do saves. A stuck table can therefore lose its room. The bot reconnects with backoff and never wakes the room. Waking stays with players, through the room page. If a room's port changes, the host updates the address; automatic rediscovery isn't in v1.

### 7.9 Admin session and Bot tab (owner's request; details are my calls)

**One admin session.** The server allows one admin client at a time, and the latest login wins. All admin traffic therefore goes through one admin session owned by the bot, on one designated connection: the host's slot in the desktop app, or a slot chosen by flag when headless. The session logs in when first needed, stays logged in, and logs in again if a command is rejected for not being logged in. Commands are queued and run one at a time.

**The host's console shares it.** While the bot is running, any `!admin ...` typed in the host's normal Console goes to that session, with no separate login. `!admin login ...` typed there is intercepted rather than sent, so it can't take the session from the bot.

**Limits to document.** A different client logged in as admin (such as the host's game client) still takes the session. The bot recovers on its next command, which in turn bumps that client. The bot stops when the desktop app closes, so hosts who want hints around the clock should run it headless on an always-on machine. Headless and Bot-tab instances shouldn't run at the same time for one room; the bot's local state file should be locked to prevent this.

**Bot tab.** Hidden until enabled, so ordinary players never see it. It provides:

- **Start/stop**, with the admin password and the players folder.
- **A slot table:** in-logic count, state, stuck time, hints used against the cap, next eligible time, connected or not.
- **Actions per slot:** pause or opt out, grant a hint now, reset cooldown. Pause and opt-out persist in the bot's state file. Grant now still uses the normal ranking and counts against the cap.
- **An admin command line** with fuzzy completion of server commands.
- **A log** of grants, why each item was chosen, and safety-check failures.

The tab must not show the host anything that would spoil their own game: counts and states for other slots are fine, but it never previews a candidate item before the hint goes out. The server's own output is shown as-is, as with any admin client.

Headless mode has the same actions except the table and buttons: it logs to stdout, and takes `--opt-out <slot>` and the admin slot as flags.

## 8. Install and configuration

`uv tool install` provides one command, `multiverse-tracker`, with subcommand `multiverse-tracker bot <address> --players-dir <path>`. The bot code must not import Qt, so it runs on a headless machine. `requires-python = ">=3.12,<3.14"`.

Archipelago isn't a pip package. **Left to the builder**, with a recommendation: on first run, download a pinned, hash-verified official Archipelago source release to the app's data directory and put it on `sys.path`, with Archipelago's runtime requirements minus Kivy and KivyMD as our dependencies. `Utils.user_path` and `local_path` must be pinned explicitly to the app's directories.

- Config: `worlds_dir` (apworlds) and `players_dir` (YAMLs), both able to point at an existing Archipelago install.
- A world whose Python dependencies are missing fails with a message naming the package and the fix.
- v1 supports one pinned official Archipelago version, 0.6.8 at the time of writing (the fork studied is at 0.6.9), and bumping it is a small, isolated change. Omit Cython, so `_speedups` falls back to Archipelago's pure-Python `LocationStore` and no compiler is needed.
- Platforms (my call): Linux first, including Wayland. macOS tested. Windows not deliberately broken.

## 9. Testing and acceptance

**Automated:**

- Address normalization: the whole table in section 6.2.
- Fuzzy matcher: `greg` ranks "Greg the Green Rupee" first, plus scoring cases.
- BK state machine with a fake clock, including the 0 → 1 → 0 cycle, restart persistence and the cap.
- Hint ranking on a small test world, including a chain requiring the necessity tier.
- Integration against a real local `MultiServer` with a password: bot connects to several slots, detects BK, delivers exactly one hint, and doesn't repeat it. A console `!admin` command runs through the shared session, and the bot recovers after another client takes admin.

**Parity (owner: deferred).** The bulk of the build goes ahead on the API and existing code. Validation and fixes against real seeds follow later, when the owner has a past seed's YAMLs and apworlds available. Don't block on that data. Until then, use bundled worlds and generated seeds for engine tests, and build a parity harness that can compare against upstream's `--list` and `--count` output once real data arrives. With the same YAMLs, seed and items, in-logic results must match UT's.

Third-party apworlds are the normal case: the group's Ocarina of Time is the Ship of Harkinian apworld, not bundled `oot`. A world that fails to load must be named in the error along with the reason. The group's games include Ship of Harkinian, Hollow Knight, Kingdom Hearts, Ape Escape, Outer Wilds, Sonic Adventure and RuneScape, among others. Treat these as the eventual parity set and as the reason apworld variety matters: don't special-case anything to a single world. Real-seed parity is not a condition for finishing the initial build, but it is required before the engine counts as validated.

**Manual, on Linux:** resizing is smooth, paste works in every text field, panes drag and split, layout and name survive a restart, and `uv tool install` works from a clean machine. A live archipelago.gg room is used to confirm the admin route, since this is so far confirmed only by reading code.

## 10. Suggested build order

1. Engine, with tests on bundled worlds and the parity harness. Everything depends on it.
2. Session process and a minimal Checks pane, connected end to end.
3. Remaining panes, normalization, persistence, matcher.
4. Bot: state machine, ranking, admin session, delivery, headless command, host guide.
5. Bot tab.

The desktop tracker is useful on its own after step 3. Steps 4 and 5 can follow without blocking it.

## 11. Left to the builder

Module layout, message format, how Archipelago is fetched (section 8), thread versus process for logic, data directory layout, the format of app settings (such as `worlds_dir` and `players_dir`), the matcher's exact scoring, styling, and how to connect the bot's generation to many slots.

## 12. Calls to review

- PySide6 for the UI.
- Separate UI and session processes.
- Non-archipelago hosts still accepted.
- Stuck count excludes glitched and excluded locations.
- All numeric BK defaults.
- Unlock-then-necessity ranking.
- Local bot state, with display-only published status.
- Bot runs as a child process of the app, with one held admin session and the host's console routed through it.
- Bot tab contents, and never previewing a candidate item.
- Bot doesn't wake rooms. The stuck timer runs whether or not the player is connected (owner), and published status changes only with the state or hint count, so an empty room can still sleep.
- Linux first, macOS tested.
