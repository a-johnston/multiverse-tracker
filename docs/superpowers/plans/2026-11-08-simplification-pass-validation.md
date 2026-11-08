# Simplification pass: implementation and validation

Implemented on `simplification-pass` from `81532f98756bbdfc4763d92e8daf907da05acf4a`.
All ten implementation tasks are complete, in separate task commits, followed by
one regression-driven fix pass after an independent full-branch review.

## Automated validation

- `QT_QPA_PLATFORM=offscreen uv run pytest`: **276 passed**. The only warning is
  AP's expected pure-Python fallback when its optional `_speedups` is unavailable.
- `uv run ruff check src tests tools`: clean.
- `uv run ruff format --check src tests tools`: clean.
- `uv run python tools/typecheck.py`: clean.
- `uv run python tools/parity.py --help`: successful; the tool is retained.
- `git diff --check`: clean.

## Independent review and fixes

A fresh reviewer inspected the exact full diff `81532f9..6e188a7`, resulting
sources, plan, design, and execution decisions. It found six Important issues
and no Critical or Minor issues. Its tools permitted source inspection but not
execution; the implementer reproduced all six issues with eight failing tests
before fixing them. The full suite was rerun after the fix pass.

1. **User-folder writes:** initializing AP without a host file and connecting
   could create `host.yaml` and `_persistent_storage.yaml`. Activation now seeds
   settings without AP's create-on-missing path, disables autosave, and routes
   AP persistence/caches to tracker data. Regressions cover missing-host setup,
   explicit AP persistence, and a complete real-server connection/disconnection.
2. **URL credentials:** embedded credentials in an address could be logged and
   persisted by AP. The session refuses such addresses before invoking AP and
   directs users to the separate fields. CLI `archipelago://` parsing still
   splits credentials into those fields. A real-process regression verifies
   rejection without password output and a subsequent ordinary connection.
3. **In-flight Race Mode:** Players evaluation and hint ranking now recheck Race
   Mode after worker awaits, before emitting rows or sending a hint. Delayed
   evaluation and ranking tests reproduce the original bypass.
4. **Assignment leakage:** restoring assignments replaces the complete engine
   mapping instead of overlaying the previous seed's entries. A runtime
   transition regression verifies the original YAML is restored for a new seed.
5. **Removed assigned YAML:** unavailable assignment targets are reported and
   dropped without blocking unrelated slot loading. Restoration finishes before
   the Players monitor starts, with stale-connection guards after its await.
6. **Stale positive ports:** URL-based connections re-resolve the room after
   connection loss. Cold-start retries are bounded and use a short delay, then
   report a readable failure. Tests cover a stale positive port becoming usable,
   startup exhaustion, and a live server moving to a different port.

## Execution decisions

- Some intermediate commits were not suite-green while old bot/end-to-end
  fixtures still depended on removed `sync_worlds`. Those fixtures were migrated
  or deleted by Task 8; no such dependency remains.
- `address.py` was temporarily retained solely for bot imports until Task 8,
  then deleted. The session/UI/CLI stopped normalizing inputs in Task 4.
- YAML assignments are persisted per seed/team, shared across the main slots;
  ignored checks and manual items retain their existing per-slot scope. This
  uses an additional seed/team JSON key so switching the main slot retains
  assignments. The disk and runtime transitions are covered by tests.
- Table header order/sort is persisted explicitly, since QMainWindow state does
  not save inner table headers. `STATE_VERSION` is 3.

No review findings are deferred. Public WebHost operation, native Linux AppImage
and Windows setup, and real-seed reconstruction parity remain manual/unverified;
see `docs/manual-verification.md`. No push or merge is part of this implementation.
