# Simplification pass: design

Date: 2026-11-08. Status: agreed in conversation, ready for planning.

## Why

Initial testing (connecting to a few slots and looking around the UI) showed that much of the functionality was poorly chosen, and that the implementation had grown enough unmanaged complexity that changing it would be painful. This pass cuts the app back to a small, well-chosen core and makes setup match how people already have Archipelago installed. Feature exploration comes after, on the simpler base.

Success: setup is "point at your Archipelago folder, paste a room URL, pick your slot"; the hint-assistant is a read-only view of who is stuck plus a manual button; a large share of production and test code is deleted rather than reworked.

## Goals

1. First-run setup driven by the user's own Archipelago data folder.
2. The managed Archipelago source matches the user's installed version, with a hash allowlist.
3. Connection is three plain fields, and a room URL supplies everything else.
4. Other players' progress comes from the WebHost tracker API, not from per-player connections.
5. The Bot tab becomes a simple **Players** view: who is BK'd, for about how long, and (for an admin) a manual "hint next best" button.
6. Hints and Checks tables get fuzzy search and stable multi-key sorting.

## Non-goals

- Using the user's Archipelago install as the importable library. Frozen builds (AppImage, Windows installer) ship bytecode for their own Python. We keep downloading the source.
- Supporting servers without a compatible WebHost API for the Players view. With a plain `host:port`, the Players view is unavailable.
- Any automatic hinting, timers, rate limits, allowances, opt-outs, recipient eligibility rules or reservation/reconciliation bookkeeping.
- Changes to the Console, the command line or the logic engine's evaluation beyond what the Players view needs.

## Anti-goals

- Re-growing policy around the hint button. The host decides who gets a hint and when.
- Auto-correcting user input (addresses, names). It previously blocked valid inputs and added code.
- Running an Archipelago version whose source hash isn't approved, without the user explicitly accepting it.

## Decided design

### 1. Settings and first run

- No default world or players folder. On first launch (no Archipelago folder in settings), the Settings dialog opens automatically and asks for the **Archipelago data folder** (for example `~/.local/share/Archipelago` on Linux).
- Settings fields:
  - **Archipelago folder** (required), chosen with the native folder picker.
  - **Players folder** override (optional). Blank means `<archipelago folder>/Players`.
- Worlds load from the Archipelago folder. The existing "copy and pack into our own `worlds/`" step (`sync_worlds`) and the list of world folders go away. See "Left to the builder" for which subfolders to read.
- The native folder picker work already done (`ui/settings_dialog.py`, uncommitted at the time of writing) is reshaped to these fields rather than kept as a multi-folder list.

### 2. Managed Archipelago version

- Read `<archipelago folder>/manifest.json`, a top-level dict with keys `buildtime`, `hashes`, `version`. `version` is an int array, e.g. `[0, 6, 8]`. Download the source tarball for that tag from GitHub (`https://github.com/ArchipelagoMW/Archipelago/archive/refs/tags/<version>.tar.gz`), as `bootstrap.ensure_archipelago` does for 0.6.8 today.
- The threat is a compromised upstream repo serving a malicious tarball, not availability. The manifest's `hashes` describe installed files, not the tarball, so they can't be used for this.
- **Missing or unreadable `manifest.json`:** only frozen installs write one. If the folder is a source checkout, read `__version__` from its `Utils.py` instead. Otherwise refuse to start, with a message that the folder doesn't look like an Archipelago install. Settings stays open so the user can pick another folder. Never fall back silently to a default version.
- Ship an approved map of `version -> tarball SHA-256` (0.6.8 is already known).
- **Known version:** download, verify, use, silently.
- **Unknown version:** before the first download is used, show a warning naming the version and the computed SHA-256. If accepted, remember the approval and run. If declined, nothing runs and the app says why.
- Archipelago still runs in a child process, as today: it holds process-wide state (world registry, cached paths, settings, world globals), and a child keeps apworld crashes away from the UI and makes reloading worlds a restart.

### 3. Connecting

- Three fields, each used exactly as typed, with no normalization or auto-correct: **Address or room URL**, **Slot name**, **Room password**. This replaces `address.py`'s normalization and its tests. (The `name@host:port` idea was dropped: that syntax is Universal Tracker's, not Archipelago's.)
- **Room URL** (`https://<host>/room/<id>`):
  1. GET the room page. That wakes a sleeping room (it sets `last_activity`).
  2. GET `/api/room_status/<id>` for `tracker` (tracker id), `players` (list of `[name, game]`) and `last_port`.
  3. Connect to `<host>:<last_port>`. After a cold start the port may take a few seconds to appear, so retry briefly.
  4. The player list can feed the slot-name field as suggestions.
- **Plain `host:port`:** connect as normal. No tracker id, so the Players view shows "Connect with a room URL to see other players".
- The previous `Connect` IPC and connection-bar validation simplify to match.

### 4. Other players' data: WebHost tracker API

- Endpoints, from `WebHostLib/api/tracker.py` in AP 0.6.8:
  - `/api/tracker/<tracker>`: per-player checked locations, received items, hints, `activity_timers` (last check time), client status. **The server memoizes the response for 60 s** (`@cache.memoize(timeout=60)`), matching the documented cache timer.
  - `/api/static_tracker/<tracker>`: groups, location totals, games, datapackage. Memoized 300 s.
  - `/api/slot_data_tracker/<tracker>`: every slot's slot_data. Memoized 300 s.
- Poll `/api/tracker` every 60 s plus a few seconds of grace. No manual refresh button, since it would return cached data. Fetch the static and slot_data endpoints once per connection.
- Assume any room URL's host runs a compatible WebHost API.
- **Hints and client status come live from the main connection, not the API.** Any client can `SetNotify` on `_read_hints_{team}_{slot}` and `_read_client_status_{team}_{slot}` for every slot. The server pushes a `SetReply` whenever a slot's hints change (`Context.on_changed_hints` / `on_client_status_change` in `MultiServer.py`). The main connection subscribes to these keys for every matched slot. The API's `hints` and `player_status` are therefore unused. The API's checked locations and received items are up to ~2 minutes stale, because the room server saves every 60 s and the API caches for 60 s on top of that.
- The only live server connection is the user's own main tracker connection. The separate bot process and its one-connection-per-player observers are removed.

### 5. Players view (replaces the Bot tab)

Mockup: `.superpowers/brainstorm/45604-1794125227/content/players-view.html` (git-ignored; open it in a browser).

- **Rows:** one per slot that has both a local YAML (matched by slot name) and a slot in the room.
- **Columns:** Slot, Game, State, In logic, Glitched, Checked (`n / total`), Last check, and a hint button column.
  - **In logic / Glitched:** counts of reachable unchecked locations, as Universal Tracker does.
    - **In logic** = the `default` + `hinted` groups.
    - **Glitched** = the `glitched` + `hinted_glitched` groups.
    - **Excluded locations never count** (`excluded`, `excluded_glitched`): many games don't mark exclusions correctly, but when the data is there, use it. This matches `ranking.rank`'s default `count_excluded=False`, so the State column and the hint button agree.
  - **State:** `BK` when In logic is 0 (glitched checks are ignored), `Goal` when client status is goal, otherwise `Going`. Client status is the live `_read_client_status_*` value. BK is a highlight only. Nothing acts on it.
  - **Last check:** time since the player's `activity_timers` entry. For a BK'd player this doubles as "approximately how long BK'd", and it survives restarts.
- **Default sort** (my call): BK first, then longest since last check, with goal-complete players dimmed at the bottom.
- **Tooltip:** the matched YAML path and the options inferred for that slot.
- **Right-click:** "Assign YAML…" to reassign the slot to a different YAML. Whether a "Use slot_data only" entry is worthwhile is left to the builder.
- **Logic for other players** runs in the existing session child process, which already generates all YAMLs jointly and evaluates loaded slots. It is fed by tracker-API data (received items, checked locations) instead of live slot connections.

### 6. Admin and the hint button

- Archipelago has no per-slot admin. Admin is `!admin login <server password>` on a connection, and only works if the room was generated with a server password.
- Two ways in, one detector:
  - an admin password field with a Log in button on the Players tab, which sends the login over the main connection;
  - the user typing `!admin login …` in the Console.
  Both are detected by the server's reply "Login successful. You can now issue server side commands." That sets an admin flag that shows the hint buttons.
- The flag clears on disconnect or reconnect, or when a reply starts with "You must first login". The server allows one remote admin at a time, so another client logging in takes admin from us silently. The next failed command then clears the flag.
- The password is never saved.
- **"Hint next best"** uses the existing definition in `bot/ranking.py`: the unreceived, unhinted progression item whose addition unlocks the most in-logic checks for that player. It sends `!admin /hint <player> <item>` over the main connection and shows the server's reply in the Console. If nothing unlocks anything, the button is disabled with a tooltip saying so.
- **No duplicate hints.** "Unhinted" is judged against the live `_read_hints_*` subscription, which updates within a round trip of the hint being created. To cover that round trip, the row remembers items it sent and excludes them from ranking until the subscribed hints include them (or the connection resets). This is the only per-player hint state. It is not a policy layer.
- Only the main tracker's admin state matters. There is no separate admin slot.

### 7. Hints and Checks tables: sort and search

- **Movable columns:** column headers can be dragged to reorder. Sorting is by the clicked column (ascending or descending), then by the remaining columns in their current left-to-right order as tie-breaks. Column order persists with the saved window state.
- **Hints default column order:** Finder, Recipient, Priority, Logic, Location, Item.
- **Priority sorts by meaning** (my call): Priority, Unspecified, No priority, Avoid, Found.
- **Checks:** columns Group, Region, Location with the same mechanism. The sort combo box is removed, since clicking Group replaces "Apworld". Group keeps its declaration-order ranking (`LocationGroup`), not alphabetical.
- **Fuzzy filter box** at the top of each pane, reusing `fuzzy.py`. A row matches if the query fuzzy-matches the row's visible text (my guess: the columns joined, so "bob lantern" finds Bob's Lantern hint). Filtering never re-sorts by match score.

## What gets deleted (expected)

- The `bot/` package: `runner.py`, `policy.py`, `store.py`, `__main__.py`, and probably `admin.py`, whose login/exchange logic is reduced to the detector above.
- `ap/stock.py`, `ap/observer.py`, and most of `ap/runtime.py`'s `BotRuntime` protocol.
- `BotHost` and all `Bot*` protocol messages.
- `address.py` normalization.
- `sync_worlds` and world-folder packing in `bootstrap.py`.
- The `worlds_dirs` setting.
- Their tests, and the docs describing them (`docs/runtime-architecture.md`, `docs/hosting-the-bot.md`, `docs/manual-verification.md`). Rewrite or trim each to the new behavior.
- `bot/ranking.py` survives, moved somewhere that fits once `bot/` is gone.

## Left to the builder

- Which subfolders of the Archipelago folder to load worlds from (`worlds/`, `custom_worlds/`, or both), and how to handle a world that duplicates one bundled in the downloaded source. Check what Archipelago itself does for the matching version, and prefer matching it.
- How to point the activated Archipelago at the user's folders without letting it write to the user's `host.yaml`. Autosave is already disabled.
- Where approved unknown-version hashes are remembered (app settings is fine).
- How a room URL is recognized versus `host:port`, and how long to retry for `last_port`.
- How tracker-API ids map onto the engine's inputs (team 0 assumed, as WebHost rooms are single-team in practice). Handle failures (404, network) as a visible status line on the Players tab, not a crash.
- Whether `tools/parity.py`, `tools/typecheck.py` and `session/seed_store.py` still earn their place, given the rest of the cut.
- Migration of old settings: dropping `worlds_dirs` and an old `players_dir` silently is acceptable.
