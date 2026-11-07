# Multiverse Tracker

A desktop tracker and a BK hint bot for [Archipelago](https://archipelago.gg) multiworlds, over one logic engine. It's a full alternative to Universal Tracker: it shows what's in logic, along with the console and hint table you'd expect, in a window that resizes smoothly and whose panes you can drag and split.

It runs each apworld's real generation and rule code, using a pinned copy of Archipelago 0.6.8 that it downloads and verifies on first run.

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

## Run the BK hint bot

The bot gives a free hint to a player who has been stuck with nothing in logic. Only the host needs it, and it needs no patched server. It runs from the **Bot tab** (View → Bot tab) or headless:

```sh
MVT_ADMIN_PASSWORD=... multiverse-tracker bot archipelago.gg:57814 --players-dir ./players
```

See [Hosting the bot](docs/hosting-the-bot.md) for the setup it needs before you generate the game.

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
