# Runtime boundaries

The Qt UI talks to one session child process over the JSON-line protocol in
`session/protocol.py`. The UI never imports Archipelago or `CommonClient`.
Credentials travel on stdin, not process arguments, and are not persisted.
Stdout is reserved for IPC; Python and native world diagnostics go to stderr.

`ap/install.py` reads the user's installed version without importing AP.
`ap/bootstrap.py` downloads the corresponding source tag into the app data
folder. It verifies SHA-256 against the shipped approval table or the user's
explicit approval before extracting anything. Unknown releases require a UI
prompt. Existing managed source directories are reused.

Activation points AP's `local_path` at managed source, `user_path` at the user's
Archipelago data folder, and `home_path` at tracker data. AP's native loader
sees `.apworld` files from both `<Archipelago folder>/worlds` and `custom_worlds`
through a session-local directory when needed. Duplicate filenames prefer
`worlds`; AP still checks archive compatibility and loads its bundled worlds.
Nothing is copied back. Settings are initialized without AP's create-on-missing
fallback; host-settings autosave is disabled. AP persistence and caches are routed
to tracker data, so neither connecting nor loading settings changes user files.

`session/client.py` owns the only server connection, console, live hints,
client-status subscriptions, and personal tracking state. A room URL is resolved
by `webhost.py`, which wakes the room page and retries its status API for a port.
Stale startup ports trigger bounded re-resolution, and lost URL connections resolve
the room again before reconnecting.
`session/players.py` shows the connected slot from the live session snapshot. It
polls WebHost progress for other players every 65 seconds, fetches totals once,
and retains the last rows during API failures, reporting the first failure of
an outage in the Console. Slots with no matching YAML remain visible for manual assignment.
Failed world loads become cached Error rows, retried only on reassignment or reconnect.
Its per-player snapshots also label other players' hints in the Hints Logic column.
The UI sends `SetPlayersEnabled` when the Players dock is closed or reopened, and before
every `Connect`. While disabled, the monitor never starts, so nothing is polled or evaluated.

`ap/logic.py` serializes all world code on the existing `LogicRunner` worker.
`engine/logic.py` jointly generates local YAMLs and evaluates matched room slots.
Other players' found-entrance datastore keys are deliberately not applied.
The Slot data dialog can request published values on demand even for slots without
matching YAMLs. Its preview merges local overrides into a copy and builds a fresh
engine on the same worker, using a snapshot of real progress and checking the
simulated location IDs or totals against known room data. It never replaces the
live snapshots or sends updates to the server, and is blocked in Race Mode.
Reconstructed logic is unvalidated; a child process is not a security sandbox.

Players is a read-only progress view. Admin login merely reveals a manual hint
button: `engine/ranking.py` chooses a positive-unlock item and the session sends
one admin command. Only sent-but-not-yet-seen item IDs are remembered in flight.
No bot, extra slot connections, hint passes, allowances, or automatic hints exist.
