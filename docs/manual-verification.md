# Manual verification

These checks can't be automated in the build environment, which has no display, no live room and no real-seed data. Nothing here has been run yet. Tick each one as you confirm it.

## Linux desktop, on Wayland

- [ ] Resizing the window is smooth, with none of the Kivy slowdown.
- [ ] Paste works in the address, name, password, console and Bot tab fields.
- [ ] Pasting `57814'` over the address field gives `archipelago.gg:57814`.
- [ ] Panes drag, tab and split, including floating one out and docking it back.
- [ ] Layout, last name and last address survive a restart.
- [ ] The console's suggestion list appears above the command line, tracks the window, and doesn't steal focus. It's a tooltip-style window, and Wayland places those differently, so look closely here.
- [ ] Text is readable in every pane. The app sets its own dark theme, so check it on both a light and a dark desktop.

## Clean machine

- [ ] `uv tool install .` works with nothing else set up.
- [ ] The first run downloads Archipelago and says so while it does.
- [ ] Offline on first run, the app says what's wrong and stays usable, and retries get slower rather than filling the console.
- [ ] macOS: the same install, and the app launches.

## Live archipelago.gg room

Use a game generated with `server_options.server_password` set.

- [ ] The tracker connects with a pasted port and a remembered name.
- [ ] The Bot tab starts, and `!admin /players` in the Console gives the result once, with no login.
- [ ] Starting or reconnecting the bot sends no hints without a pass.
- [ ] A stuck-only pass gives a stuck player one confirmed hint, with one `!admin /hint` chat line.
- [ ] A selected-player pass with the stuck-only filter off helps a player who still has checks in logic.
- [ ] Multiple selection, hints per player and the displayed upper bound agree; opted-out players never receive pass hints.
- [ ] Unvalidated reconstructions require explicit experimental-logic opt-in, and race/world/mismatch safeguards still block delivery.
- [ ] Cancel stops unsent hints, preserves any delivered hints, and shows partial results.
- [ ] Stop/restart during a pass reconciles pending hints but never resumes sending.
- [ ] A player who has left can receive a manually requested hint; the table makes no human-presence claim.
- [ ] A room connection password works independently of the admin password.
- [ ] A slot name with a space or apostrophe gets a hint.
- [ ] Logging in as admin from a game client bumps the bot, and the bot recovers on its next command.
- [ ] The room going to sleep shows as disconnected, the bot doesn't wake it, and it reconnects once a player wakes it.
- [ ] The room still sleeps on schedule with the bot attached and nobody playing. The bot's keep-alive `Bounce` every 100 seconds shouldn't count as activity, so this confirms it.
- [ ] Unplugging the network for a few minutes makes the bot notice, reconnect, and resume within about 5 minutes of the room being reachable.
- [ ] `multiverse-tracker bot` explains that standalone mode was removed and directs the user to the Bot tab.

## Real-seed parity with Universal Tracker

This is what validates the engine. It needs a past seed's YAMLs and apworlds, ideally covering Ship of Harkinian, Hollow Knight, Kingdom Hearts, Ape Escape, Outer Wilds, Sonic Adventure and RuneScape.

For each game, connect to the same room with the same items:

1. Run Universal Tracker with its `--list` option and save the output to `ut.txt`.
2. Compare: `uv run python tools/parity.py --ours-yamls DIR --ut-output ut.txt --address HOST:PORT --name SLOT`. It exits 0 on a match and otherwise lists both sides. Set `MVT_ROOM_PASSWORD` for a room with a password. Add `--exclude-glitched` if Universal Tracker's `enable_glitched_logic` setting was off, and `--format location` if its output format was Location.

- [ ] Every game in the set matches, or each difference is explained.
- [ ] Third-party apworlds load, and one that can't be loaded is named along with the reason.
- [ ] Check `/explain` and `/get_logical_path` on a world that implements the `explain_*` hooks. The test world doesn't, so only the fallback path has been exercised.
