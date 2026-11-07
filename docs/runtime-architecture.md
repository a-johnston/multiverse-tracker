# Runtime boundaries

Multiverse Tracker treats Archipelago as a process-scoped runtime, not as a normal instance-local dependency. AP has module registries, cached paths, settings and world-specific global state. World calls are serialized on one worker thread, inside child processes, away from Qt. A process provides lifecycle/crash isolation, not a security sandbox.

## Application interfaces

`ap/runtime.py` defines the AP-neutral `BotRuntime` protocol and immutable observations/results. Importing it does not import Archipelago or Qt. The hint coordinator accepts a `RuntimeFactory`, so alternate host integrations, cooperative trackers or test backends can be added without changing the Bot tab or hint-pass policy.

The protocol supports:

- starting/stopping observations;
- reading current slot observations, with seed/team/slot identity, revision, readiness, reconstruction confidence and hints;
- obtaining candidates for a particular revision;
- requesting one hint with structured confirmed/rejected/uncertain delivery;
- sending explicit host admin commands.

A backend must enforce race/world/mismatch safeguards and check both the revision and the application-supplied `allowed` callback again at the actual send boundary. This prevents cancellation or a new opt-out during admin login/queueing from sending an unsent hint. `rejected` for hint delivery must mean no hint request was sent. Once a network side effect is possible but unconfirmed, return `uncertain`, not `rejected`. This distinction is required for safe allowance accounting. Backends must not silently certify reconstruction just because generation succeeded or location IDs match.

`ap/stock.py` implements that protocol using AP networking and `ap/observer.py` slot observers. These observers are peers of the desktop session, not subclasses of it: they have no personal overrides, UI snapshots, completion data or desktop persistence. They schedule only dirty slots for evaluation. The stock adapter still needs one slot connection per player and a textual remote-admin session; wrapping the protocol does not remove those upstream constraints.

`ap/logic.py` provides the desktop's worker-backed `LogicService`: load, evaluate, explain/inventory commands and diagnostics. AP world/state objects stay behind the facade. `ap/runtime.py:bootstrap_engine` centralizes runtime activation for the desktop, bot and parity tool. Activation disables AP's host-settings autosave; this app reads those defaults but does not own `host.yaml`.

## Policy and presentation

`bot/policy.py` contains bounded pass options and recipient checks. `bot/runner.py` coordinates a round-robin pass over those observations, persists reservations before delivery, and reconciles interrupted attempts. It neither imports AP nor reads a CommonContext's private state. It never sends on a timer and never resumes a pass after restart.

The desktop status strip explicitly labels reconstructed logic as unvalidated; legacy server-written automatic-bot status is no longer subscribed to or displayed. The UI communicates with the desktop and bot workers through the private JSON-line protocol in `session/protocol.py`. Credentials stay on stdin; stdout is reserved for IPC while world output goes to stderr. Pass progress contains counts only; candidate names appear only after confirmed delivery.

The wrapper remains an internal package for now. A separately published library can be extracted after the boundary has real clients beyond this app; no second daemon, remote service, custom AP fork or new networking implementation is required.

## Reconstruction limitations

The compatibility engine still runs AP/UT generation conventions, including joint YAML generation and fallback regeneration where needed. This is intentionally contained rather than rewritten during the hint-assistant refactor: replacing those paths with independent generation for every world would require compatibility evidence.

No real-world reconstruction is currently marked verified. The stock backend distinguishes slot-data reconstruction from YAML approximation for diagnostics, but both require explicit experimental-logic opt-in for passes. Validation requires real-seed comparisons across meaningful option/entrance variations, not just synthetic-world tests or identical location sets. A future backend can supply verified observations backed by an explicit compatibility profile or an authoritative generation-time export.
