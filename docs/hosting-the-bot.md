# Hosting the BK hint bot

The bot watches every slot in a game. When a player is connected and has had nothing in logic for a while, it gives them a free hint for the item most likely to get them moving. Only the host runs it. Other players don't install anything, and it works on a stock server, including rooms hosted on archipelago.gg.

## Before you generate the game

**The admin password has to go in before generation.** You can't add it to a game that's already generated.

1. In `host.yaml` on the machine that generates the game, set `server_options.server_password` to a password of your choice. It's stored in the game's data, so a game you generate locally and upload to archipelago.gg keeps it.
2. Optionally, set a high `server_options.hint_cost` so that the bot's hints are effectively the only hints.
3. Fix any random options in the YAMLs you keep for the bot. The bot generates its own copy of each world from these YAMLs, so a rolled option such as `random` can leave its logic out of step with the real game. Use the rolled values instead.

Keep every player's YAML, along with the apworlds, in folders the bot can read.

## Start the bot

### From the desktop app

1. Choose **View → Bot tab**. It's hidden until you enable it, and stays enabled.
2. Fill in the room address, the admin password and the players folder. **Admin slot** should be your own slot; it's filled in from your last connection.
3. Choose **Start bot**. The bot generates every world, which can take a while, then connects to each slot.

The bot runs as a separate process, so it won't slow down your own tracker, but it stops when you close the window. The password is sent over a private pipe and is never saved, so you enter it each time.

### Headless

Use this if you want hints around the clock on an always-on machine:

```sh
export MVT_ADMIN_PASSWORD=...
multiverse-tracker bot archipelago.gg:57814 --players-dir ./players \
    --admin-slot Riley --opt-out "Sam" "Jo"
```

If `MVT_ADMIN_PASSWORD` isn't set, the bot asks for the password when run from a terminal. Without `--admin-slot`, it uses the first slot by name. Worlds come from the folders set in the desktop app's Settings, stored in the same data directory. Logs go to stdout.

Don't run both for one room. On one machine, a state lock refuses the second bot. Nothing stops two bots on different machines, so don't do that either.

The bot can't join a room that also has a connection password. It reports the problem and stops.

## What players and the host will notice

- **A burst of join messages** each time the bot starts, one for each slot.
- **Slots that look online.** The bot connects to every slot, so `!players` counts its connections and a slot can look connected when only the bot is there.
- **One chat line per hint,** such as `Riley: !admin /hint Sam 7770000`, plus a masked login line when the bot logs in. The server echoes all admin commands, and the bot can't turn that off.

## How hints are decided

A slot's stuck count is the number of unchecked locations reachable in normal logic, plus reachable entrances that aren't connected yet. Glitched logic and excluded locations don't count. The bot works this out itself, so a player's `/ignore` or `/manually_collect` can't change it.

A hint goes out once all of these are true:

- The count has been at or below the threshold for the stuck time, and that timer only runs while the slot is eligible.
- The slot isn't paused or opted out, and hasn't reached its goal or a state where it can already beat the game.
- A player appears to be connected.
- Race mode is off, the world allows tracking, and the safety check passed.

After a hint, the slot waits out the cooldown and must also make progress before it can earn another one. Progress means the count reached 3, or the player made 5 new checks. Moving between 0 and 1 available checks earns nothing.

The hint is for a progression item the player hasn't received and has no open hint for. Items are ranked by how many locations they unlock right away, then by how many locations depend on them, then by name. The bot watches for the hint to appear, tries up to 3 candidates, and only counts a hint it has seen.

### Changing the numbers

There's no configuration file. The defaults are plain constants in `src/multiverse_tracker/bot/settings.py`:

| Setting | Default | Meaning |
|---|---|---|
| `threshold` | 0 | A count at or below this counts as stuck |
| `stuck_minutes` | 10 | How long a slot must stay stuck |
| `cooldown_minutes` | 30 | Minimum time between hints |
| `rearm_at` | 3 | Reaching this count re-arms a slot after a hint |
| `rearm_checks` | 5 | Making this many new checks also re-arms it |
| `max_hints_per_slot` | 10 | Most hints a slot can get in one seed |
| `count_excluded` | False | Whether excluded locations count as available |

Edit the file and reinstall with `uv tool install --force .`.

## Controls

The Bot tab's slot table shows each slot's count, state, stuck time, hints used, next eligible time and presence. Select a row to use these:

- **Pause / Resume** and **Opt out / In:** stop hints for that slot. Both survive a restart.
- **Grant now:** send a hint straight away, even if the player reads as "not seen" or isn't stuck. It uses the normal ranking and counts against the cap.
- **Reset cooldown:** clear the slot's cooldown.

The table never shows a candidate item before the hint goes out, so it can't spoil your own game. The log names an item only after its hint is confirmed.

Headless mode has no such controls. Use `--opt-out` for a slot that shouldn't get hints.

## Admin commands

While the bot is running, it owns the room's admin session, and `!admin ...` typed in your normal Console goes through it. You don't need to log in, and `!admin login` is blocked so that it can't take the session from the bot. Changing `server_password` through the bot is refused as well.

The server allows one admin client at a time, and the latest login wins. If another client logs in as admin, such as your game client, it takes the session. The bot logs in again on its next command, which in turn bumps that client.

## Limits

- **"Not seen" players.** The server doesn't tell the bot who was already connected before it started. Those players read as absent until they make a check or rejoin, so they won't get automatic hints until then. Grant now still works.
- **Presence is a best effort.** A disconnect message doesn't say which kind of client left, so counts can be slightly off.
- **Room sleep.** Hosted rooms shut down after a period with no activity (2 hours by default), and open connections don't count as activity. The bot never wakes a room: it keeps retrying the connection, and resumes when a player wakes the room from its page. Its hint limits and cooldowns are kept.
- **Port changes.** If a room comes back on a different port, stop the bot and start it again with the new address.
- **Safety check.** If the locations in the bot's generated world don't match the server's for a slot, that slot gets no hints and the log says so. This usually means a rolled YAML option.
- **Lost state.** Hint limits are stored locally in the app's data directory, under `bot/`. If that file is corrupt, the bot refuses to run rather than resetting anyone's limits. Restore or delete the file to continue.
