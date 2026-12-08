# Multiverse Tracker

A tracker for [Archipelago](https://archipelago.gg) multiworlds heavily inspired by [Universal Tracker](https://archipelago.miraheze.org/wiki/Universal_Tracker). In addition to showing hints, checks, and the console, a players tab is also displayed showing the multiworld progress and, if the worlds and configs are available, how many in-logic and glitched checks are available for each slot. If logged in as the room admin, a button to auto-hint the most useful next item for a given slot is available. Each view can be broken out as a window, stacked as tabs, or put into panes.

## Install

Requires Python 3.12 or 3.13. [uv](https://docs.astral.sh/uv/) recommended to build and install locally.

```sh
uv tool install git+https://github.com/a-johnston/multiverse-tracker.git

# or

git clone git@github.com:a-johnston/multiverse-tracker.git
uv tool install --editable multiverse-tracker
```

## Usage

```sh
multiverse-tracker
multiverse-tracker https://archipelago.gg/room/<id> --name abc
multiverse-tracker archipelago.gg:<port> --name abc
multiverse-tracker archipelago.gg:<port> --name abc --password secret
```

On first run, point at your Archipelago data folder (for example `~/.local/share/Archipelago`). The tracker looks for `.apworld` files in `worlds/` and `custom_worlds/`, and for player YAMLs in `Players/` unless you choose a different players folder. By default, Archipelago version is inferred from info in the data folder, but if that info is not available the version can be manually selected.

To see other players' progress, connect with a room URL (ie `https://archipelago.gg/room/...`). Optionally right-click a slot to manually assign its yaml or set tracker overrides for its slot data. Drag columns to rearrange - column order is used as an ordering tie breaker. Right click the table header to resize the columns to the current panel width. If nothing is focused, `c` and `h` are shortcuts for the filter input fields.

Use the Layout menu to save and switch between pane arrangements; each saved layout includes the window size and the Checks and Hints columns. View › Theme switches between matching the system, Dark and Light, and Settings › Appearance changes the font and each theme's colors.

## Commands

The standard client commands and `!` server commands work as usual, plus these:

| Command | Description |
|---|---|
| `/ignore`, `/unignore`, `/ignore_all`, `/list_ignored`, `/reset_ignored` | Hide locations from Checks, for this seed |
| `/manually_collect`, `/reset_manually_collect` | Count an item for logic without receiving it, for this seed |
| `/inventory`, `/prog_inventory`, `/event_inventory`, `/event_locations` | Show what you have |
| `/explain`, `/explain_more`, `/get_logical_path` | Show why something is or isn't in logic, where the world supports it |
| `/debug_info` | Show world, version and generation diagnostics |

Logic is hidden if either race mode or disable_ut is set.

## Development

```sh
uv run prek run --all-files   # Ruff lint/format and ty (same checks as the commit hooks)
uv run python tools/typecheck.py  # ty only; downloads verified AP source on first run
QT_QPA_PLATFORM=offscreen uv run pytest                         # unit and integration tests
QT_QPA_PLATFORM=offscreen uv run pytest -m 'not integration and not benchmark'  # quick feedback
QT_QPA_PLATFORM=offscreen uv run pytest -m integration          # integration tests only
uv run pytest -m benchmark tests/test_fuzzy.py                 # opt-in search timing checks
```

The type-check command caches the pinned Archipelago source under `.cache/` without
importing or running worlds. After its first run, `uv run ty check .` and editor type
checking resolve those imports too. The initial download requires network access.

`tools/parity.py` compares our in-logic set with saved Universal Tracker `--list` output for the same seed.

Licensed under MIT. See [NOTICE](NOTICE) for attribution.
