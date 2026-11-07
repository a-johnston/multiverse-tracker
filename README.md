# Multiverse Tracker

A desktop tracker and interactive hint assistant for [Archipelago](https://archipelago.gg) multiworlds. It shows what's in logic, along with the console and hint table you'd expect, in a window whose panes you can drag and split.

An isolated runtime wrapper runs each apworld's real generation and rule code, using a pinned copy of Archipelago 0.6.8 that it downloads and verifies on first run. Neither the UI nor hint-pass policy needs Archipelago objects. See [Runtime architecture](docs/runtime-architecture.md).

## Install

You need [uv](https://docs.astral.sh/uv/). Python 3.12 or 3.13 is required, and uv fetches one if needed.

```sh
uv tool install .
```

## Use the tracker

```sh
multiverse-tracker
multiverse-tracker 57814 --name Riley
multiverse-tracker archipelago://Riley:password@archipelago.gg:57814
```

The first launch downloads Archipelago into the app's data directory, so it needs network access. Set `MULTIVERSE_TRACKER_HOME` to use a different directory.

Then open **Settings…** and set:

- **World folders:** where your `.apworld` files are. You can point this at an existing Archipelago install's `custom_worlds` folder. Separate several folders with `;`.
- **Players YAML folder:** the YAMLs for the game. The tracker needs your slot's YAML to work out logic. Without one, the console still works and tells you what's missing.

The address field accepts anything you might paste: `57814`, `57814'`, `archipelago.gg:57814` or `/connect archipelago.gg:57814`. A bare port uses `archipelago.gg`. Your last address and name are remembered separately.

### Panes

- **Checks:** what's in logic, grouped as in Universal Tracker. Right-click a location to ignore or explain it.
- **Hints:** a sortable table with each hint's logic state. Double-click a priority to change it.
- **Console:** server messages and a command line. Suggestions are fuzzy, so `!hint greg` finds "Greg the Green Rupee". Enter sends the highlighted suggestion, and Escape closes the list and keeps what you typed.

Drag a tab to split panes. The layout is restored the next time you launch.

### Commands

The standard client commands and `!` server commands work as usual, plus these:

| Command | What it does |
|---|---|
| `/ignore`, `/unignore`, `/ignore_all`, `/list_ignored`, `/reset_ignored` | Hide locations from Checks, for this seed |
| `/manually_collect`, `/reset_manually_collect` | Count an item for logic without receiving it, for this seed |
| `/inventory`, `/prog_inventory`, `/event_inventory`, `/event_locations` | Show what you have |
| `/explain`, `/explain_more`, `/get_logical_path` | Show why something is or isn't in logic, where the world supports it |
| `/debug_info` | Show world, version and generation diagnostics |

Race mode and a world's `disable_ut` setting are respected: logic stays hidden in both cases.

## Use the hint assistant

Open **View → Bot tab**. Only the host needs it, and it works on an unmodified server. Nothing sends automatically: choose selected or all included players, optionally limit the pass to players with no checks in logic, choose hints per player and an allowance, and run a bounded **hint pass**. You can also include players already in go mode. Cancel stops unsent hints, not hints already delivered.

Real-seed logic is currently unvalidated, so hint passes require explicitly enabling **Allow experimental / unvalidated reconstructed logic**. Location mismatches, race mode, world tracking restrictions and opt-outs cannot be overridden.

The bot remains a background worker launched by the desktop, but the standalone/headless bot command has been removed. See [Using the Bot tab](docs/hosting-the-bot.md) for generation setup, confirmation and interrupted-pass behavior.

## Development

```sh
uv run prek run --all-files   # Ruff lint/format and ty (same checks as the commit hooks)
uv run python tools/typecheck.py  # ty only; downloads verified AP source on first run
uv run pytest                 # everything
uv run pytest -m integration  # only the tests that start a real server or generate real worlds
```

The type-check command caches the pinned Archipelago source under `.cache/` without
importing or running worlds. After its first run, `uv run ty check .` and editor type
checking resolve those imports too. The initial download requires network access.

`tools/parity.py` compares our in-logic set with saved Universal Tracker `--list` output for the same seed. [docs/manual-verification.md](docs/manual-verification.md) lists the checks that can't be automated.

## Limits

Real-seed parity with Universal Tracker hasn't been run yet, so treat in-logic results as unvalidated until it has. Linux comes first and macOS is tested. Windows isn't deliberately broken, but nobody has tried it.

Licensed under MIT. See [NOTICE](NOTICE) for attribution.
