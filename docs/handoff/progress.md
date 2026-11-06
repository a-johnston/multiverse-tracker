# SDD ledger — plan: docs/superpowers/plans/2026-11-05-multiverse-tracker.md
Spec: docs/superpowers/specs/2026-11-05-multiverse-tracker-design.md
Branch: build/initial (in place, no worktree)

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
