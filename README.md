# Multiverse Tracker

A tracker for [Archipelago](https://archipelago.gg) multiworlds heavily inspired by [Universal Tracker](https://archipelago.miraheze.org/wiki/Universal_Tracker). In addition to showing hints, checks, and the console, a players tab is also displayed showing the multiworld progress and, if the worlds and configs are available, how many in-logic and glitched checks are available for each slot. If logged in as the room admin, a button to auto-hint the most useful next item for a given slot is available.

## Install

Requires Python 3.12 or 3.13. Recommended to use [uv](https://docs.astral.sh/uv/) to build the venv, pyproject, and add to the path:

```sh
uv tool install .
```

## Usage

```sh
multiverse-tracker
multiverse-tracker https://archipelago.gg/room/<id> --name abc
multiverse-tracker archipelago.gg:<port> --name abc
multiverse-tracker archipelago.gg:<port> --name abc --password secret
```

On first run, point at your Archipelago data folder (for example `~/.local/share/Archipelago`). The tracker reads its version and looks for `.apworld` files in both `worlds/` and `custom_worlds/`. If the same archive filename appears in both, `worlds/` takes precedence. The tracker never changes your `host.yaml` or copies worlds back.

Set the Players folder config option to override the default `<Archipelago folder>/Players`. Your own slot uses live server data. To see other players' progress, connect with a WebHost room URL. If a slot doesn't match a local YAML automatically, right-click it in Players and choose **Assign YAML**. YAMLs with the same player name are listed by filename so you can choose the right one.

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

For full options or an **Error** explanation, right-click the row and choose **Copy slot details**. Hover over a cell in Checks, Hints, or Players for its full value. In Players, **Checked** adds the completion percentage and **Last check** adds the local timestamp. The Console reports whether setup or live evaluation failed; `/debug_info` lists the selected YAML, world version, and checksums. The AP version in the footer is the local runtime; hover over it for the connected server and seed generator versions when reported. **Unvalidated** means the tracker reconstructed the logic locally, not that evaluation failed.

### Preview slot data overrides

In **Players**, right-click a slot and choose **Slot data…**. The server values are read-only. Enter JSON values in the **Override** column (for example, `0` for Ship of Harkinian's `no_logic` field), then click **Preview logic**. Use **Find a field** to search by name (`big goron` finds `big_goron`); the best matches are listed first. Leave a field blank to keep the server value. To start from the original JSON, right-click the field and choose **Copy server value**, then paste into **Override**. **Reset overrides** clears your edits; they aren't saved when you close the popup.

The preview uses actual received items and completed checks, but runs in a separate local world. It never changes the room, live counts, or hint ranking. Other slots still need a WebHost room URL, but you can open their slot data without a matching YAML. Some worlds need a YAML to reconstruct logic or ignore slot-data values entirely. Matching known checks does not verify the simulated rules. Previews are unavailable in Race Mode.

### Checks and Hints

The compact **Logic** column uses color instead of text. Hover for the exact state, including when no logic data is available. Checks uses lavender for hinted, cornflower blue for glitched, and orchid for hinted + glitched. Hints uses green for found. Out-of-logic locations have no dot.

- **Checks:** Uncheck **Hide out of logic** to see all unchecked, non-ignored locations. **Hide excluded** still applies independently. Location labels omit leading words already shown in Region; hover or search for the full name.
- **Hints:** Check **Hide found** to keep only outstanding hints. The Priority dropdown is visible for unfound hints you receive, including item-link group hints. Other hints are read-only. Right-click a hint and choose **Copy row** to copy a sentence like `Alice's Lantern is at Bob's Tower`. While a search is active, Hints sorts by match quality; clearing the filter restores the column sort.
- Both filters underline the characters that matched. In Hints, `from:` is short for `finder:` and `to:` for `recipient:`. Combine fields and free text, for example `from:adam to:"Player Two" lant`. Checks supports `region:`, `location:`, and `logic:`.

**In logic** and **Glitched** count remaining locations that are neither excluded by the world nor ignored in the tracker. **Skipped** counts remaining excluded or ignored locations once; hover for the breakdown. These locations still count toward the room's **Checked / Total**.

**Settings… → Search** applies to Checks, Hints, Slot data, and Console suggestions. Turn off **Enable fuzzy search** to require every term to appear as a case-insensitive substring. Quoted phrases in table filters then match as a phrase. With fuzzy search on, raise **Minimum fuzzy score** (default: 50%) to reject weaker matches, or check **Require every search term** to allow typos without dropping whole terms. Changes apply without reconnecting.

Drag column dividers to resize manually. Right-click a Checks, Hints, or Players column header to fit the visible columns to the pane while keeping their relative widths where possible.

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

`tools/parity.py` compares our in-logic set with saved Universal Tracker `--list` output for the same seed. [docs/manual-verification.md](docs/manual-verification.md) lists the checks that can't be automated.

Licensed under MIT. See [NOTICE](NOTICE) for attribution.
