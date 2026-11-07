# Using the Bot tab

The hint assistant lets the admin control the pace of a multiworld. It observes players and recommends progression hints, but **never sends a hint without an explicit pass**. Players need no additional software, and it works with stock servers, including archipelago.gg.

## Before generation

1. Set `server_options.server_password` in the generator's `host.yaml`. This is the remote **admin password**, not the optional room connection password. It must be included before generation; uploading the generated game preserves it.
2. Keep the players' YAMLs and matching apworld versions available to the desktop app. Fix random YAML options where possible.
3. Optionally increase `server_options.hint_cost` if you want free admin hints to be the main source of hints.

The runtime reconstructs worlds; it does not receive the original access rules from the server. Even fixed YAML options and identical location IDs do not prove the rules or randomized entrances match. Real-seed parity is not yet validated. Both YAML-based and slot-data-based reconstructions are labeled **unvalidated**, and every pass must explicitly opt into experimental logic until a backend provides genuinely validated observations.

## Start

1. Choose **View → Bot tab**.
2. Enter the room address, admin password, and players folder. Optionally specify the admin slot (otherwise the first YAML slot by name is used).
3. If the room requires a connection password, enter that separately.
4. Choose **Start bot** and wait for fresh state. Starting, reconnecting, or changing controls never sends hints by itself.

World folders come from the app's Settings. The background process isolates world execution from Qt; it is not a security sandbox for untrusted apworld code. Closing the app stops it. Passwords travel over the private pipe and are not saved.

There is no standalone/headless bot mode. `multiverse-tracker bot` now directs you to the Bot tab. The private `--ipc` worker is an implementation detail, not a supported service interface.

## Run a hint pass

- **Recipients:** all included players, or selected rows (multiple selection is supported). Opt-outs always apply, including to selected rows.
- **Only players with no checks in logic:** on by default; turn it off to give hints based on the group's pace rather than stuckness. The count includes unchecked, normally reachable non-excluded locations and reachable unconnected entrances. Personal ignore/manual-item settings never affect it.
- **Hints per player this pass:** 1–10. Everyone gets a first turn before anyone gets a second.
- **Per-player allowance for this seed:** the maximum reserved attempts per player, across restarts. Zero means unlimited. Changing it applies to the next pass and never erases history.
- **Include players already in go mode:** optional. Players who have reported goal completion are still skipped.
- **Allow experimental / unvalidated reconstructed logic:** explicit consent for unvalidated recommendations; off by default.

The button shows an upper bound, not a promise. Race mode, world restrictions, reconstruction mismatches, missing/stale state, open hints, exclusions and allowances can reduce delivery. No item names are shown before confirmation. Progress and the log show confirmed, skipped and uncertain outcomes.

Candidates are progression items not already received or covered by an open hint. Immediate local unlock count determines rank; name breaks ties, including chains with no immediate unlock. This is a useful local heuristic, not a claim about the best item for the entire multiworld.

Only one pass runs at a time. Options are fixed for that pass, but a newly applied opt-out still blocks unsent requests. **Cancel pass** skips unsent hints and lets the current request settle. It cannot retract a delivered hint. Stop/close may interrupt that settlement; durable intent is retained.

## Confirmation and interrupted passes

An allowance is reserved and saved **before** asking the server for a hint. A command echo is not delivery confirmation: the runtime looks for a new corresponding hint, including item-link receivers.

- **Confirmed:** the hint appeared; history records it.
- **Rejected before sending:** no network side effect occurred; the reservation is refunded.
- **Uncertain:** it may have happened; the reservation stays, no different candidate is retried, and further passes for that player are blocked.

On reconnect/restart, fresh server hints reconcile pending intent. Existing hints from before the request are not mistaken for confirmation. **Interrupted passes are never resumed automatically.**

If an uncertain request remains unresolved, select the player and choose **Acknowledge uncertain delivery…**. This explicitly allows future manual passes while retaining the spent allowance. It neither refunds nor resends the old request. If a hint arrives after acknowledgment, it remains a server hint but is no longer reconciled as a confirmed entry in local history.

Exclusions, counts and pending intent are stored per seed/player in the app's `bot/` data directory. Old autonomous-bot history is migrated without resetting used hints; former paused slots become opted out. Corrupt history disables delivery rather than silently resetting allowances.

## Server behavior and limits

- The stock backend still connects once per player because ordinary AP connections expose received items/checks per slot, not as a room-wide spectator stream. Expect join messages and slots appearing online when only the bot is attached.
- The bot does not infer human presence. Offline players can be included; use opt-outs or selected recipients to control assistance.
- Opening/closing connections and sending hints can save the server. There are no periodic status-storage writes or timer-triggered hints. An inactive room should still sleep; unstable connections can delay it.
- The bot does not wake hosted rooms. It reconnects when someone wakes the room, with reconnect delays capped at five minutes. A port change requires stop/start with the new address.
- Do not run two bots for the same room. A local per-seed lock rejects a second instance on the same machine; it cannot exclude another machine.
- Admin commands typed in the Bot tab or the normal Console use the bot's serialized admin session while it runs. Login/password changes are managed privately. Another client's admin login can take the session; the bot reauthenticates on a later command.
- The stock server echoes admin commands. One chat line per hint cannot be suppressed by this client.
- Free-form admin commands are explicit host actions, not hint passes; pass allowances/history do not account for raw `/hint` commands.
- A world's evaluation/recommendation failure skips that player, not the whole room. Authentication, seed-identity or history failures disable the bot safely.
- World tracebacks are under `logs/bot.log` in the app's data directory.
