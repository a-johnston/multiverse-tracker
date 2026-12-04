# Manual verification

Automated tests cover synthetic worlds, API response shapes, and a real local AP
server. The real-install and public-WebHost checks below have not been run.

## Setup and version approval

- [ ] On Linux, select the AppImage's Archipelago **data** folder (typically
  `~/.local/share/Archipelago`), not the AppImage executable.
- [ ] On Windows, select the installed Archipelago folder containing its manifest
  and user worlds. Confirm the native folder picker and paths with spaces work.
- [ ] First run opens Settings. Cancel exits without starting a session. An empty
  or invalid folder shows an inline error and cannot be accepted.
- [ ] Leave Players blank to use `<Archipelago folder>/Players`; try an override.
  Confirm each Browse button starts at the configured or default folder.
- [ ] Confirm bundled and custom worlds load as the matching AP release expects.
  Compare the user folder before and after; `host.yaml` must never change.
- [ ] Try an unknown AP version: the prompt names the version and SHA-256. No
  extracts or world imports happen before approval. No leaves a readable status
  without repeated prompts; Yes persists approval and restarts the session.
- [ ] Try offline setup and a hash mismatch: failures are readable, never an
  implicit fallback to another version.

## Room connection and Players

Use a room generated with `server_options.server_password` set for admin tests.

- [ ] Paste a **warm** archipelago.gg `/room/<id>` URL, enter your slot, connect.
- [ ] Repeat with a **cold** room. It wakes, waits for a usable port, then connects.
  A room that cannot start gives a readable failure; port zero is never used.
- [ ] Address, slot name and room password are sent as typed, including spaces.
  Invalid inputs are not silently repaired. The room password is never saved.
- [ ] A plain `host:port` shows your live slot in Players and explains that a room URL is needed for other slots.
- [ ] In a WebHost room, Players shows unmatched slots with progress but no logic counts. Right-click to assign a YAML.
- [ ] If two local YAMLs use the same player name, neither is picked automatically. The assignment menu lists both filenames.
- [ ] A slot whose apworld isn't installed shows an Error row with the reason in Copy slot details, and no hint button.
- [ ] Hints in another evaluated player's world use the appropriate logic dot and show In logic / Glitched / Not in logic on hover.
- [ ] Closing Players stops tracker requests (check the room's traffic or a proxy); reopening resumes them.
  A missing YAML or broken world must not block the other rows.
- [ ] In logic and Glitched omit excluded and ignored locations. Skipped counts unchecked excluded and ignored locations once, with a tooltip breakdown. Checked / Total still shows room progress.
- [ ] Zero in-logic checks highlights BK; completed players say Goal and sort last,
  dimmed. BK sorts first, then the oldest last check (unknown time sorts oldest).
- [ ] Last check survives restart and its relative label updates every 30 seconds.
  Hover over it for the local timestamp, or over Checked for the completion percentage.
  WebHost progress can lag by about two minutes; there is no manual refresh.
- [ ] Temporarily block the tracker API or return 404/503: the status explains the
  failure, rows remain, only one console message appears per failure streak,
  and the next 65-second poll retries and clears the status on success.
- [ ] Right-click a row and Assign YAML. Check its tooltip/options and that the
  assignment survives reconnect, a different main slot, and restarting the app.
- [ ] Open Slot data for your local slot and an unmatched WebHost slot. Try a valid JSON override, invalid JSON, preview, and reset. Check that the original values, room progress, and hint ranking remain unchanged. Race Mode and disconnect must not leave a usable preview open.
- [ ] Login via the Players password field; it clears and hint buttons appear.
  Repeat via `!admin login …` in Console. Check settings, console and logs for
  absence of room/admin passwords.
- [ ] Click Hint next best twice quickly: it must never send the same item twice.
  An item with no positive immediate unlock produces no hint command.
- [ ] Test a name containing spaces/apostrophes. Check the server's hint reply.
- [ ] Disconnect/reconnect or revoke admin from another client: buttons disappear
  on disconnect or on the next "You must first login" reply. Nothing hints on its own.
- [ ] Let the server sleep and wake, and unplug/replug the network. It reconnects
  without creating per-player connections or duplicating console output.

## Tables and desktop

- [ ] Drag Hints/Checks columns. Click a header: ties follow the remaining visual
  column order, ascending even when the clicked column is descending.
- [ ] Hints Priority sorts Priority, Unspecified, No priority, Avoid, Found. Only unfound hints for the connected recipient (including item-link groups) show a dropdown, without admin login. Finder-only hints and found hints are read-only.
- [ ] Checks defaults to logic group order, not alphabetical labels. Verify the compact column, colors, and hover labels, including a blank cell for unreachable locations and a green dot for found hints.
- [ ] Uncheck Hide out of logic to show normally unreachable unchecked locations. Ignored locations stay hidden and Hide excluded still works. Hide found in Hints removes only found hints.
- [ ] The Checks filter grows as the panel widens. Location labels omit words already shown at the start of Region; hover, filter, and Explain still use the full name.
- [ ] Filter across columns (e.g. `bob lant`) and by specific fields (e.g. `finder:bob item:"Cave Key"`). Verify the underline and that Hints ranks by relevance regardless of header order; clearing restores the column sort.
- [ ] Check aliases (`from:bob to:alice`). In Settings → Search, turn fuzzy off: typos no longer match in existing table filters or Console suggestions. Re-enable fuzzy, raise the score or require every term, and check that weaker results are removed without reconnecting.
- [ ] Restart: column order, sort, hide toggles, search preferences, window layout, last address and name survive.
- [ ] Drag/split/float docks; verify readable dark-theme colors and smooth resizing.
- [ ] Check Console suggestions on Wayland, macOS and Windows; they must not steal focus.

## Real-seed parity with Universal Tracker

For each real game/options/entrance variation, save UT's `--list` output, then run:

```sh
uv run python tools/parity.py --ours-yamls DIR --ut-output ut.txt --address HOST:PORT --name SLOT
```

Set `MVT_ROOM_PASSWORD` for a protected room. Use `--exclude-glitched` if UT's
`enable_glitched_logic` was off, or `--format location` for Location-only output.
The tool uses the configured Archipelago folder and version. It exits 0 on a
match and lists differences otherwise. No real-seed parity claim is made yet.

- [ ] Compare meaningful real-world variations and explain every mismatch.
- [ ] Verify `/explain` and `/get_logical_path` on a world implementing those hooks.
