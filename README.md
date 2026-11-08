# Multiverse Tracker

A desktop tracker and interactive hint assistant for [Archipelago](https://archipelago.gg) multiworlds. It shows what's in logic, along with the console and hint table you'd expect, in a window whose panes you can drag and split.

One isolated session process runs each apworld's real generation and rule code using a managed copy of Archipelago that matches your installed version. Downloads are SHA-256 verified before use. The UI never imports Archipelago. See [Runtime architecture](docs/runtime-architecture.md).

## Install

You need [uv](https://docs.astral.sh/uv/). Python 3.12 or 3.13 is required, and uv fetches one if needed.

```sh
uv tool install .
```

## Use the tracker

```sh
multiverse-tracker
multiverse-tracker https://archipelago.gg/room/ROOM_ID --name Riley
multiverse-tracker archipelago.gg:57814 --name Riley
multiverse-tracker archipelago://Riley:password@archipelago.gg:57814
```

On first run, **point at your Archipelago data folder** (for example `~/.local/share/Archipelago` for a Linux AppImage, or your Windows Archipelago install). The tracker reads its version and user worlds from `worlds/`. It never changes your `host.yaml` or copies worlds back.

Leave **Players folder** blank to use `<Archipelago folder>/Players`, or choose an override. Local YAMLs are needed to reconstruct player logic. Without your YAML, the console still works and explains what's missing.

The matching Archipelago source is downloaded into the tracker's data directory, so initial setup needs network access. Unknown releases require explicit approval of their SHA-256 before extraction or execution. Set `MULTIVERSE_TRACKER_HOME` to change the tracker data directory.

**Paste a room URL**, enter your slot name and optional room password, and connect. A sleeping room is woken and its connection port resolved automatically. A plain `host:port` also works, but has no Players progress view. All three fields are used exactly as typed: no bare-port expansion, trimming or auto-correction. Only the last address and name are saved, never passwords. In the UI, addresses containing embedded credentials are refused; use the separate fields. The CLI still accepts `archipelago://` links and separates their credentials before launching the UI.

### Panes

- **Checks:** what's in logic, grouped as in Universal Tracker. Right-click a location to ignore or explain it.
- **Hints:** each hint's logic state. Double-click a priority to change it. In both tables, drag columns to choose sort tie-break order and use the fuzzy Filter box to search across visible text. Column order and sorting survive restart.
- **Players:** read-only progress for room slots matched to local YAMLs, with BK players first and completed players dimmed last. Hover for the YAML and options; right-click to assign another YAML.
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

## Players and manual hints

Players progress comes from the room's WebHost tracker API, polled every **65 seconds**. Checked locations and items can be about two minutes behind; hints and goal status arrive live over the main server connection. API failures keep the last rows and show a retry status. There is no manual refresh.

**In logic** counts default + hinted checks; **Glitched** counts glitched + hinted-glitched checks. Excluded checks never count. **BK** means zero checks in logic, not a hint policy. Other players' entrance tracking is approximate.

A slot whose world can't be loaded (missing apworld, broken YAML, a world error) still gets a row, marked **Error**, with the reason in its tooltip. It isn't retried on every poll; assign it another YAML or reconnect to try again.

Every player Players has evaluated also labels the **Logic** column in Hints, so a hint in someone else's world reads In logic, Glitched or Not in logic instead of just "Other world".

**Closing the Players tab turns the feature off**, via View → Players or the tab's close button. Then there's no tracker API polling and no logic for other players, and Hints goes back to "Other world" for their locations. Tabbing away from it doesn't count. A room URL is still resolved to connect, since that's how the port is found.

If the seed has an admin/server password, enter it in Players and click **Log in**, or type `!admin login …` in Console. Hint buttons appear only after a successful login. **Hint next best** sends one hint for a progression item with a positive immediate unlock. Two quick clicks exclude items already sent while waiting for the live hint update. Passwords are not saved or logged.

There are no automatic hints, hint passes, allowances or extra player connections. All console input goes to the same session. Reconstructed logic remains unvalidated.

## Development

```sh
uv run prek run --all-files   # Ruff lint/format and ty (same checks as the commit hooks)
uv run python tools/typecheck.py  # ty only; downloads verified AP source on first run
QT_QPA_PLATFORM=offscreen uv run pytest                 # everything
QT_QPA_PLATFORM=offscreen uv run pytest -m integration  # real-server integration tests
```

The type-check command caches the pinned Archipelago source under `.cache/` without
importing or running worlds. After its first run, `uv run ty check .` and editor type
checking resolve those imports too. The initial download requires network access.

`tools/parity.py` compares our in-logic set with saved Universal Tracker `--list` output for the same seed. [docs/manual-verification.md](docs/manual-verification.md) lists the checks that can't be automated.

## Limits

Real-seed parity with Universal Tracker hasn't been run yet, so treat in-logic results as unvalidated until it has. Linux comes first and macOS is tested. Windows isn't deliberately broken, but nobody has tried it.

Licensed under MIT. See [NOTICE](NOTICE) for attribution.
