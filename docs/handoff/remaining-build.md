# Remaining build — Tasks 6–15

The owner requested all remaining tasks and will run the independent whole-branch review. Milestones below are implemented and self-reviewed, not independently reviewed. Global constraints and the original spec remain binding.

## Task 6

Implemented atomic per-seed/team/slot ignore/manual persistence, tracker commands over the single logic worker, and UI-independent explanation/path ports with apworld hooks and friendly unknown-name results. Standard CommonClient commands remain. Race mode blocks explanation/inventory operations. Seed keys are JSON tuples, not filesystem paths.

RED: `uv run pytest tests/test_seed_store.py -q` → missing module. GREEN/full: `uv run pytest -q` → **173 passed, 1 skipped**. New real-server tests prove ignore/manual changes survive reconnect, manual items do not alter received inventory, and unknown paths keep the console usable. Unit test guards all three explanation commands in race mode. Existing OSRS optional-dependency skip remains.

## Task 7

Added Qt shell, tabbed/dockable saved layouts, connection bar paste normalization/validation, separate name/address settings, password prompt, settings dialog for world/YAML folders, QProcess JSON host with crash notification/restart, and headless CLI help/URL credential parsing. Moved PySide6 to runtime dependencies. UI imports no AP; Qt imports are confined to ui. RED: shell collection failed before ui existed. GREEN/full: **181 passed, 1 skipped**. Tests include saved layout/connection defaults, paste, single typing, process messages/crash, stopped-host restart cancellation and import boundaries.

## Task 8

Added model-based Checks/Hints, real-id ignore/explain/priority actions, shared palette, plain colored console with bounded history, status counts/BK display, and window wiring. Model refreshes preserve stable selection and pixel scroll. Checks expose/persist apworld/region/location sort and hide-excluded options. Known hints only come from server data; console text is never HTML. RED: pane module missing. GREEN/full: **186 passed, 1 skipped**. Automated refresh, actions, priority, console escaping/history and status tests pass offscreen.

## Task 9

Added custom fuzzy popup above the console line, character highlighting, command/item/group/location contexts, exact-name acceptance, escape and history. Admin login/password-change commands are excluded from history. RED: missing command_line module. GREEN/full: **193 passed, 1 skipped**. `uv tool install --force .` succeeded in isolated /tmp UV_TOOL_DIR/UV_TOOL_BIN_DIR (avoiding replacement of the owner's tools), and the installed command's --help printed without UI/network startup. This verifies packaging on this machine, not clean-machine/Wayland acceptance.

## Task 10

Added pure BK policy with eligibility-held timers, cooldown+hysteresis, caps, failed retries and force/reset controls; one frozen settings module; atomic, validated per-seed records with a crash-safe kernel lock and PID marker. Corrupt policy state fails closed rather than resetting limits. Restart resets only elapsed-time sampling, not limits/cooldown. Added pending_item for durable grant reconciliation in Task 13. Ruling: kernel-held locks replace racy PID-check/unlink locking; stale PIDs are reclaimable after the owner exits, without inode-replacement races. RED: missing bot modules. GREEN/full: **200 passed, 1 skipped**; timer/rearm/zero-one-zero/restart/lock/corruption tests pass.

## Task 11

Added isolated deterministic hint ranking (unlock, necessity, name), progression-copy accounting, received/open-hint exclusion and post-grant reason strings. Optional count_excluded keyword carries the operational setting without introducing configuration. RED: missing ranking module. GREEN/full: **202 passed, 1 skipped**. Real fixture-world tests verify chain necessity, partial-chain unlock and exclusions.

## Task 12

Added best-effort nonbot presence, shell-safe Unicode/player-name hint commands and one serialized admin session with lazy login, session-bump recovery, generic credential-safe authentication errors and explicit invalidation on disconnect. Password-changing admin commands are rejected (including alternate whitespace/quoting) to preserve session ownership and secrecy. Stock AP has no command-result terminator; generic output collection uses a fixed reply window and grant success still requires the independent hint confirmation in Task 13. RED: missing admin module. GREEN/full: **209 passed, 1 skipped**. Quoting, presence, reuse/relogin, serialization and wrong-password tests pass.

Next: Task 13.
