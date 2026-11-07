# Handoff: continue the Multiverse Tracker build

**The build is complete: all 15 tasks are implemented, and `docs/handoff/progress.md` has the final review. What remains is in `docs/manual-verification.md`. The rest of this document describes the process used to get here, and its checkpoint details are historical.**

You're continuing a build on `build/initial`. This document, the spec, the plan and the ledger hold the handoff. The latest resumption completed Task 5 on the owner's Mac; independent subagent review was unavailable. Start from the checkpoint below rather than redoing finished tasks.

## Read these

1. `docs/superpowers/specs/2026-11-05-multiverse-tracker-design.md`: the spec, the binding authority.
2. `docs/superpowers/plans/2026-11-05-multiverse-tracker.md`: the 15-task plan. Its Global Constraints bind every task. Its header mentions superpowers skills; they aren't available here, so follow this document instead.
3. `docs/handoff/progress.md`: the ledger. Tasks 1–5 are implemented. Task 4 has a direct review and Task 5 a self-review; independent review remains outstanding.

Trust the ledger and `git log` over your memory, including after any context compaction. Never re-dispatch a task marked complete.

## Where to start

1. Confirm you're on branch `build/initial`, and run `uv sync --locked` and `uv run pytest`. Latest macOS/Python 3.13 result: 168 passed, 1 skipped (OSRS needs optional `requests`), with the expected `_speedups` fallback warning. On another platform, investigate and record differences.
2. Read `docs/handoff/task-4-review.md` and `docs/handoff/task-5-report.md`, especially the Task 6 carry-forward section. Task 5's base is `e7ae5a5`; its implementation and handoff are committed together. If independent reviewer tools are available, review this checkpoint before proceeding.
3. Continue from Task 6: client commands, explain hooks and per-seed persistence.

## Environment

- No remote: you can't push or open PRs. Commit to `build/initial`. The owner fetches and lands with `devbox review` and `devbox land`. Don't merge to `main`.
- No worktrees. This clone is already isolated.
- Upstream code to port from isn't in this repo. Clone it outside the repo:
  ```sh
  git clone --branch tracker https://github.com/FarisTheAncient/Archipelago /tmp/upstream
  git -C /tmp/upstream checkout d923c75
  ```
  Upstream's tracker lives in `worlds/tracker/`. It sits on Archipelago 0.6.9, while we pin 0.6.8; where they differ, 0.6.8 wins. Our pinned source is what the bootstrap downloads, and the test fixture caches it.
- The guest has no display. Tests use `QT_QPA_PLATFORM=offscreen`. Real desktop behavior (Wayland resizing, clipboard) stays on the owner's manual checklist from Task 15.
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Implementers must `git add` specific paths.

## The process

When subagent tools are available, use the controller/implementer/reviewer process below. Never run two implementers at once. Always set the subagent's model explicitly. When those tools are unavailable, implement and self-review directly, record that limitation in the ledger, and do not claim an independent review.

Keep artifacts in the git-ignored `.superpowers/sdd/`, and pass file paths to subagents rather than pasting content. Keep `docs/handoff/progress.md` as the ledger, and commit it with each completed task so it survives this instance.

### For each task

1. Record `BASE=$(git rev-parse HEAD)`.
2. Write the task's section of the plan to `.superpowers/sdd/task-N-brief.md`. Choose the report path `.superpowers/sdd/task-N-report.md`.
3. Dispatch the implementer. Model: `sonnet` for one or two files with clear requirements, `opus` for integration or design-heavy work. Tell it:
   - Where the task fits, in one line.
   - Read the brief first; it holds the requirements and exact values.
   - The interfaces and decisions from earlier tasks the brief can't know (see "Carry forward" and the ledger), and your resolution of any ambiguity. Don't paste project history.
   - Follow the brief's TDD steps: focused tests while iterating, the full suite once before committing.
   - Commit its work. Do not spawn subagents. Self-review by reading its own diff.
   - Write the full report to the report path: what was built, test results, RED and GREEN evidence with commands and output, files changed, concerns.
   - Reply in under 15 lines: status (`DONE`, `DONE_WITH_CONCERNS`, `BLOCKED`, `NEEDS_CONTEXT`), commits, one-line test summary, concerns, report path.
4. Handle the status. Read concerns. For `NEEDS_CONTEXT`, supply it. For `BLOCKED`, change something: more context, a stronger model, a smaller piece, or a ruling on the plan.
5. Write the review package: `{ git log --oneline BASE..HEAD; git diff --stat BASE..HEAD; git diff -U10 BASE..HEAD; } > .superpowers/sdd/review-BASE..HEAD.diff`.
6. Dispatch the reviewer (`sonnet`; `opus` for large or subtle diffs) with the brief, report and package paths, plus the binding constraints copied verbatim. Tell it:
   - This is a task-scoped gate, and the implementer's report is unverified claims. Rationales never downgrade a finding.
   - Read the package once. Don't crawl the codebase; check outside the diff only for a concrete named risk. Don't mutate the checkout. Don't spawn subagents.
   - Don't re-run the suite; run a focused test only for a specific doubt. Noise in reported test output is a finding.
   - Return a spec verdict (Missing, Extra, Misunderstood; ⚠️ for what the diff can't show), strengths, Critical/Important/Minor issues with file:line, and Approved or Needs fixes. Important means the task can't be trusted until fixed. Polish and broader coverage are Minor. Anything the brief mandates that's a defect is Important, labeled plan-mandated.
   - Never tell a reviewer what not to flag.
7. Resolve ⚠️ items yourself; a real gap counts as a failed review.
8. Fix loop, for spec ❌, Critical, Important, or a confirmed gap. Maximum 5 rounds:
   - Rounds 1–3: resume the same implementer with the findings verbatim. If you can't, start a fresh one with the brief, report and findings.
   - Rounds 4–5: a fresh implementer on a stronger model, told a prior attempt failed and to read the report.
   - Each round: fix, re-run the covering tests, append a fix report (changes, tests, command, output), then a scoped re-review of the fix diff only. It gives ADDRESSED or NOT ADDRESSED per finding, new breakage in the fix, and out-of-scope observations, which go to the ledger and don't extend the loop.
   - Minor findings go straight to the ledger as deferred and never enter the loop.
   - After round 5, adjudicate only then. Park what isn't load-bearing with a ruling; for what is, rule on the smallest change that unblocks dependent work, and carry it into the next dispatch.
   - Don't fix findings yourself.
9. Ledger lines, then commit the ledger:
   - `Task N: fix round R/5 (X addressed, Y open — one-liners; commits a..b)`
   - `Task N: minor (deferred): ...`
   - `Task N: complete (commits base..head, review clean)` or `(…, K parked)`

### Rulings, not stalls

Don't wait on the owner for conflicts, ambiguity or plan defects. The spec is binding, the plan argues from it, and your judgment settles what neither answers. Record each as `Ruling: <what you decided> — <why> — <what it costs if wrong>`.

Stop and ask only for: an irreversible or destructive operation; a security-sensitive action; a side effect outside this clone that norms say to ask about; or a plan so broken every path forward is a guess.

### At the end

1. Run a whole-branch review on the most capable model available: package `main..HEAD`, spec, plan, and the ledger's deferred-minor and parked lines to triage. Check especially that the boundaries hold (`ui` never imports Archipelago, bot never imports Qt) and that the password can't leak.
2. If it finds issues: one fix dispatch with the complete list, one scoped re-review, then adjudicate leftovers. No second wave.
3. Tell the owner the branch is ready for `devbox review`. Include:
   - **"Rulings I made":** every `Ruling:` line in the ledger, in order, each with its cost if wrong.
   - Test results, deferred items and the manual checklist.
   - Anything unverified, stated plainly.

Leave `docs/handoff/` in place; the owner decides when to remove it.

## Carry forward

- **Task 5:** pass `slot_number` to `LogicEngine.load_slot(..., *, slot_number=None)`, an addition Task 4 made so items carry a source location. Task 4's reviewer should judge it. Unknown item ids raise `EngineError`, so handle that as a `Problem`. `hinted_in_logic` counts only the `hinted` group. Sort settings and `hide_excluded` are left to the UI.
- **Task 7:** move `PySide6` from the dev group to runtime dependencies. `multiverse_tracker.cli:main` is the declared console script and doesn't exist until then.
- **Task 11:** `without_names` removes every copy, received or extra, and wins over `extra_names`. The ranking examples were only checked by hand.
- **Third-party apworlds are the norm** (the group's Ocarina of Time is the Ship of Harkinian apworld). Folder worlds must be packed as `.apworld` to load from the user worlds directory, with `version` and `compatible_version` in `archipelago.json`. About 10 bundled worlds fail to import for lack of optional dependencies, which is expected.
- **Task 2 follow-up for final review:** `'57814` (a leading stray character) is rejected. The owner's complaint is exactly stray characters from quick copy-paste, so this probably should be fixed.
- **Task 15:** `docs/manual-verification.md` isn't in its file list; create it anyway.
