# SDD ledger — plan: docs/superpowers/plans/2026-11-05-multiverse-tracker.md
Spec: docs/superpowers/specs/2026-11-05-multiverse-tracker-design.md
Branch: build/initial (in place, no worktree)

**Current checkpoint:** All 15 tasks are implemented, and a whole-branch review ran on Opus 5.5 in the implementing session, so it isn't independent. Latest verification on Linux ARM64, Python 3.13: `uv run pytest` → 271 passed, 1 skipped; `uv run pytest -m integration` is part of that run. See "Final review" at the end of this file. Left for the owner: `docs/manual-verification.md`, including real-seed parity.

Ruling: work on branch build/initial without a worktree — repo holds only docs, so a worktree adds nothing and asking would stall — costs little if wrong; main is untouched.
Ruling: fixture YAMLs use non_local_items for all progression — otherwise Alice's Free checks could give her Cave Key and Task 13's expected hint would vary by seed — cost if wrong: none for behavior, test-only.
Ruling: added test_failed_apworld_is_named to Task 4 and Ship of Harkinian to the parity set — owner said third-party apworlds are the norm; controller promised clear load errors — small extra scope in Task 4.
Ruling: keep bundled oot in Task 4 smoke test even though the group uses SoH — it's a free large-world check — slight extra test time.

## Pre-flight scan
| Rows | Produces / consumes | Finding |
|---|---|---|
| T1→T4,T5 | ap_home, test world, activate | consistent |
| T2→T7 | normalize, settings | consistent |
| T3→T9 | fuzzy.match, Match | consistent; positions test (0,5,9) checked by hand |
| T4→T5,T6,T11,T13 | LogicEngine, Snapshot | consistent; count_excluded on evaluate and count_with |
| T5→T6,T7,T8,T13,T14 | protocol messages | T13 extends protocol, listed as Modify; consistent |
| T7→T8,T9,T14 | MainWindow.add_pane, SessionHost | consistent |
| T8→T9,T14 | console_pane | both list Modify; consistent |
| T7→T13 | test_boundaries | T7 creates, T13 adds Qt test; consistent |
| T10→T13 | step, confirm_grant, fail_grant, force_grant, reset_cooldown | consistent |
| T11→T13 | rank | consistent |
| T12→T13 | PresenceTracker, AdminSession, hint_command | consistent |
| T13→T14 | Bot messages, BotRunner | consistent |
| T1 self | tests vs code | needed non_local_items and pytest config: ruled, fixed |
| T2 self | agree | table values traced |
| T3 self | agree | requires start bonus so Greg beats "Bag of Gregarious Eggs" |
| T4 self | agree | counts traced: 2, 5, 3 |
| T5 self | agree | |
| T6 self | agree | |
| T7 self | agree | paste via textEdited, test indices traced |
| T8 self | agree | |
| T9 self | agree | |
| T10 self | agree | 0-1-0 and rearm traces checked by hand |
| T11 self | agree | unlock and necessity traced on test world |
| T12 self | agree | |
| T13 self | agree after T1 fix | |
| T14 self | agree | |
| T15 self | manual-verification.md missing from Files list | harmless; implementer creates it |

Task 1: complete (commits 5ca842f..0722b21, review clean)
Ruling: sync_worlds packs world folders into .apworld zips instead of copying folders — AP 0.6.8 only imports zips from the user worlds dir (verified in worlds/__init__.py) — low cost if wrong.
Task 1: minor (deferred): test glob misses .archipelago-* temp dir (test_bootstrap:473); mtime skip path untested; sync_worlds raises on missing source and never prunes; rename outside try; certifi unused for download; conftest cache None under no:cacheprovider; NOTICE needs upstream copyright text when UT code is ported; PySide6 must move to runtime deps in Task 7; ~10 bundled worlds fail noisily on import, Task 4 should name failures clearly.
Task 2: complete (commits 0722b21..d42f2ae, review clean)
Task 2: minor (deferred): `'57814` and `port 57814` are rejected though the brief says last digit run (owner's complaint is stray characters, so triage this at final review); over-long port raises ValueError not InvalidAddress; settings test gaps (non-dict root, save cleanup); URL password containing / or @ misparsed.
Task 3: fix round 1/5 (2 addressed, 0 open — broad query speed, speed test coverage; commits 9ef8f26..76fe374)
Task 3: complete (commits d42f2ae..76fe374, review clean)
Task 3: minor (deferred): wall-clock tests could be flaky on slow CI; _NAME_CACHE up to 500k entries; spaces in query match literally rather than fzf-style terms; limit<=0 unguarded.
Task 4: implemented, review pending (base 76fe374, head d45e110; report docs/handoff/task-4-report.md). Implementer status DONE_WITH_CONCERNS; 112 passed, 1 skipped (osrs needs requests). Concerns: additive slot_number on load_slot; prepare() isolates bad YAMLs rather than failing all; without_names semantics undefined by brief; yamlless, regen and glitched tests use monkeypatched hooks; no third-party apworld or parity data tested.
Ruling: move remaining work to a devbox instance — owner's request; auto mode blocks most scripting on the host — cost: conversation context is lost, so docs/handoff/README.md replaces it.
Ruling: the committed docs/handoff/progress.md is now the ledger, replacing .superpowers/sdd/ — git-ignored files don't reach the guest — cost: ledger commits add noise to the branch.

## Resumption: Task 4 review and Task 5

Ruling: implement and review directly in the supplied checkout because this session exposes no subagent tools — preserves progress without claiming unavailable independent gates — cost if wrong: the new code has only a self-review until a future independent review.
Task 4: complete (implementation 76fe374..d45e110, direct review approved; docs/handoff/task-4-review.md). Accepted additive slot_number, good-YAML isolation and documented without_names semantics; no blocking engine defect found. Independent review remains unverified.
Task 5: complete (base e7ae5a5, implementation and ledger in this commit; self-review complete, independent review unavailable). Added private UTF-8 JSON IPC, coalescing logic worker, headless SessionClient and process, generated-seed/server fixtures and 56 new tests. Full suite: 168 passed, 1 skipped; integration: 16 passed, 1 skipped. Existing skip: OSRS needs optional requests. Expected _speedups fallback warning remains; pinned OOT AST warning flood is narrowly filtered.
Task 5: self-review fixes: change-deduplicated entrance callbacks, ignored malformed display-only BK values, explicit UTF-8 stdin, normalized Connected address, and nonblocking/cancellable password prompts.
Task 5: deferred/unverified: no Linux/Windows execution, hosted-room test, third-party parity, or independent review. Ignore/manual persistence and tracker-specific commands deliberately remain Task 6. No new optional runtime dependencies.

## Tasks 6-14 and the wip commit

Tasks 6-14 were implemented by a session without subagent tools; see `docs/handoff/remaining-build.md`. Commit 4bed139 ("wip", same session) added `tools/parity.py` and small fixes to address parsing, manual items in explain, and `/debug_info`.

## Final review

Ruling: review inline rather than through a subagent, because the session's instructions reserve subagents for explicit requests — the reviewer also wrote the fixes, so it's not independent — cost if wrong: a fresh reviewer might find more, and the owner's own review remains useful.
Ruling: commit to `build/initial`, as the handoff directs — cost if wrong: none, the owner fetches and lands it.
Ruling: force one dark Fusion theme — the group colors from UT are only readable on dark, and the default rows were #dddddd on white on a light desktop — cost if wrong: anyone wanting a light theme needs a palette per theme.
Ruling: a hint in another player's world shows "Other world" rather than the plan's "Not in logic" — we only know this slot's logic, so the old text was false — cost if wrong: one more state to read in the column.
Ruling: bound PySide6 to `>=6.8,<7` — `uv tool install` ignores `uv.lock`, so an unbounded dependency could pick up a breaking major version — cost if wrong: a bump at the next Qt major.
Ruling: give the timing test in test_fuzzy.py the best of three runs and keep the 100 ms limit — it failed once at 144 ms during a full run and passed alone — cost if wrong: a real slowdown of under 3x on two of three runs could slip through.

Method: read the spec and all source for Tasks 6-14, then ran the real window, session process, bot process and server together offscreen and looked at screenshots. That run found what the fake-host UI tests couldn't, and it's now `tests/ui/test_end_to_end.py`.

Fixed, each with a test that failed first:
- The Console repeated `!admin` output 2-3 times and picked up everything the bot's connection heard, because the bot forwarded all server text and then the joined result again.
- Admin results arrive as `AdminCommandResult`, which the admin session never received. Its failure detection could never fire, and `.ok` was true only because the chat echo arrived. The old test passed on the echo alone.
- Checks and Console text was nearly unreadable on a light desktop.
- `!hint ` plus Enter hinted the alphabetically first item, spending the player's points.
- Introduced by the wip commit: `192.168.1.5` connected to `archipelago.gg:5`, and `host1` to port 1.
- `tools/parity.py` left out glitched rows by default, but upstream's `--list` includes them, so glitch-logic worlds would report false differences.
- Enter in the address or name field disconnected a connected session.
- A session that died at once restarted every second forever (offline on first run, say). It now backs off to 60 s.
- A grant abandoned because the player moved on or left took the 30-minute failed-hint penalty.
- A failed `!admin` from the Console gave no feedback. Grants that delivered nothing weren't logged.
- The Bot table showed `1.79402e+09` and raw seconds and booleans. Next eligible time was missing from the status strip.
- The Bot tab's players folder wasn't remembered. The bot's status stayed on "Bot connecting" forever.
- `test_boundaries` passed without checking anything when run from another directory.

Added the plan-named tests that were missing: CLI URL prefill and the password prompt. Added a Stop then Start of the bot in one process, which worked.

Checked against upstream `d923c75`: the `--list` format, and that `worlds/tracker` has no separate license, so NOTICE's copyright lines are right. NOTICE now also names the ported explain, command and client code.
`uv tool install --force .` worked in an isolated tool directory on this machine. `--help` and `bot --help` printed with no display.

Minor (deferred, not fixed):
- Child process stderr is discarded by `SessionHost`, so tracebacks from worlds aren't kept anywhere. Sending them to a log file needs a check that nothing sensitive reaches it.
- `BotRunner._update_all` evaluates every slot on any slot's update. It's coalesced and on the worker, but may be slow with many large worlds.
- The bot saves state with an fsync for each slot every tick.
- While a session auto-reconnects the button reads Connect, so auto-reconnect can only be stopped by connecting elsewhere or closing.
- Reconciling a pending grant after a restart could match an older hint for the same item and count one hint too many. It errs towards fewer hints.
- A Grant now that fails during a cooldown leaves the slot stuck, rather than back in cooldown.
- `/explain_more` has no location completion.
- `ap_home` needs pytest's cache plugin, so `-p no:cacheprovider` errors.
- Some tests from the plan are merged into broader tests rather than kept under their plan names.

## Owner review fixes (2026-11-06)

Independent review of `8a2d74e`. Each fix has a test that failed first.

Ruling (owner): stuck slots qualify for hints whether or not the player is connected, because the player being there doesn't change what the hint does. This replaces the spec's presence condition. Presence stays as a display in the Bot tab.
Ruling (owner): stuck time can include time a machine was suspended, because that time really passed.

Ruling: publish BK status only when the state or hint count changes, not when the next eligible time moves — otherwise a slot with nothing to hint causes a server save every retry, and an empty room never sleeps — cost if wrong: the time shown in a player's status strip can be out of date; the Bot tab's stays current.
Ruling: presence resets only when the admin connection drops, and a `Part` from the bot's own connection is recognized by the tags at the end of its text — the server's wording could change — cost if wrong: the Presence column would show players as "not seen". It no longer affects hints.
Ruling: a login with no reply is retried and only an explicit rejection is fatal — cost if wrong: a truly dead admin route logs failed grants every cooldown rather than stopping.
Ruling: restore upstream's keep-alive `Bounce` and cap the reconnect delay at 5 minutes — a `Bounce` doesn't save — cost if wrong: needs the live-room sleep check in `docs/manual-verification.md`.
Ruling: a world is pruned only when a folder scanned in that call no longer holds it, because the desktop app and a `--worlds-dir` bot share `data/worlds` — cost if wrong: worlds from a folder removed from settings stay until deleted by hand.
Ruling: add `requests` as a dependency because OSRS needs it and RuneScape is in the group's set — cost if wrong: a small extra install.
Ruling: child stderr goes straight to a 0600 log file, so nothing can redact it. Passwords travel on stdin and tracebacks don't include local values — cost if wrong: a world that prints a secret would log it.

Not fixable in code: the server saves when a slot's status changes, so bot connects and disconnects count as activity on a hosted room. It's documented in the host guide and covered by the live check.

Unverified, stated plainly: no display, Wayland or macOS run from this session; no live archipelago.gg room; no real-seed parity; `explain_*` hooks are only tested through the fallback path; no third-party apworld has been run. The admin route is confirmed against a local stock server only.
