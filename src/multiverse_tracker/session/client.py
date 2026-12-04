"""Archipelago client for the desktop session, with no UI imports.

Activate the pinned source before importing this module. All world access runs
through LogicRunner, including loading and entrance callbacks.
"""

from __future__ import annotations

import asyncio
import copy
from collections.abc import Callable, Coroutine
from dataclasses import asdict
from typing import Any, ClassVar, cast
from urllib.parse import urlsplit

from CommonClient import CommonContext, server_loop
from NetUtils import HintStatus
from Utils import __version__ as AP_RUNTIME_VERSION

from multiverse_tracker.ap.logic import LogicService
from multiverse_tracker.engine.logic import LoadProblem, LoadResult, LogicEngine
from multiverse_tracker.engine.snapshot import ReceivedItem, Snapshot
from multiverse_tracker.paths import data_dir
from multiverse_tracker.session import protocol as p
from multiverse_tracker.session.commands import TrackerCommands
from multiverse_tracker.session.players import PlayersMonitor
from multiverse_tracker.session.runner import LogicRunner
from multiverse_tracker.session.seed_store import SeedData, SeedStore
from multiverse_tracker.webhost import RoomRef, WebHostError, parse_room_url, resolve_room

# Upstream doubles the delay forever. A room can sleep for days, and it must not take as long again to notice it woke.
MAX_RECONNECT_SECONDS = 300
ROOM_START_ATTEMPTS = 10

# Server commands are not in CommonClient's command registry.
SERVER_COMMANDS = (
    "!help",
    "!players",
    "!hint",
    "!hint_location",
    "!remaining",
    "!missing",
    "!status",
    "!alias",
    "!release",
    "!collect",
    "!countdown",
    "!admin",
)


class SessionClient(CommonContext):
    extra_tags: ClassVar[frozenset[str]] = frozenset({"Tracker"})
    game = ""
    items_handling = 0b111
    command_processor = TrackerCommands
    count_excluded = False
    archipelago_version = AP_RUNTIME_VERSION
    server_seed_name: str | None = None  # Not provided by CommonContext until 0.6.8.

    def __init__(
        self,
        engine: LogicEngine,
        emit: Callable[[p.Message], None],
        runner: LogicRunner,
    ) -> None:
        self.emit = emit
        self.logic = LogicService(engine, runner)
        self.runner = runner
        self._epoch = 0
        self._loaded = False
        self._slot_name = ""
        self._slot_data: dict[str, Any] = {}
        self._race_known = False
        self._entrance_keys: tuple[str, ...] = ()
        # Captured per generation and accessed only by the logic worker. Some
        # entrance hooks append edges and must not run again for every item.
        self._applied_entrances: dict[str, Any] = {}
        self._tasks: set[asyncio.Task[Any]] = set()
        self._last_names: p.Names | None = None
        self._snapshot: Snapshot | None = None
        self.load_problem: LoadResult | None = None
        self.evaluation_error: str | None = None
        self.seed_store = SeedStore(data_dir() / "seeds.json")
        self.ignored: set[int] = set()
        self.manual: list[str] = []
        self.assignments: dict[str, str] = {}
        self.admin = False
        self._identified = False  # Connected arrived for the current connection.
        self._room: RoomRef | None = None
        self._room_attempts = 0
        self._room_ever_connected = False
        self._tracker = ""
        self._input_address = ""
        self._input_name = ""
        self._reconnect_delay = self.starting_reconnect_delay
        # Upstream's keep_alive stays on. Pings are off, so its Bounce is the only way to notice a silently dropped
        # connection. A Bounce doesn't save, and saves are what count as room activity, so it can't keep a room awake.
        super().__init__()
        self.tags = self.tags | self.extra_tags  # 0.6.7 shares the base tag set between clients.
        self.processor = TrackerCommands(self)
        self.players = PlayersMonitor(self, self.logic)

    @property
    def current_reconnect_delay(self) -> int:
        # Cold rooms can briefly advertise yesterday's nonzero port.
        if self._room and not self._room_ever_connected:
            return 1
        return self._reconnect_delay

    @current_reconnect_delay.setter
    def current_reconnect_delay(self, value: int) -> None:
        self._reconnect_delay = min(value, MAX_RECONNECT_SECONDS)

    def spawn[T](self, coroutine: Coroutine[Any, Any, T]) -> asyncio.Task[T]:
        task = asyncio.create_task(coroutine)
        self._tasks.add(task)

        def done(finished: asyncio.Task[T]) -> None:
            self._tasks.discard(finished)
            if not finished.cancelled() and (error := finished.exception()) is not None:
                self.logic_error(error)

        task.add_done_callback(done)
        return task

    def logic_error(self, error: BaseException) -> None:
        self.emit(p.Problem("logic_error", f"Logic update failed: {error}"))

    async def connect_to(self, address: str, name: str, password: str) -> None:
        if not name:
            self.emit(p.Problem("name", "Enter a slot name before connecting."))
            return
        try:
            parsed = urlsplit(address if "://" in address else "ws://" + address)
            if parsed.username is not None or parsed.password is not None:
                self.emit(
                    p.Problem("address", "Use the separate Slot name and Room password fields, not credentials in the address.")
                )
                return
        except ValueError:
            self.emit(p.Problem("address", "Invalid address. Check the address or room URL."))
            return
        await self.disconnect()
        self.reset_session_state()
        self._input_address, self._input_name = address, name
        self._room = parse_room_url(address)
        self._room_attempts = 0
        self._room_ever_connected = False
        self._tracker = ""
        epoch = self._epoch
        if self._room:
            self.emit(p.Status("connecting", "Waking room…"))
            try:
                room = await asyncio.to_thread(resolve_room, self._room)
            except WebHostError as error:
                if epoch == self._epoch:
                    self.emit(p.Status("error", str(error)))
                return
            if epoch != self._epoch:
                return
            address, self._tracker = room.address, room.tracker
        self.username = name
        self.password = password
        self.server_address = address
        self.disconnected_intentionally = False
        self.emit(p.Status("connecting", f"Connecting to {address}"))
        self.server_task = asyncio.create_task(server_loop(self, address), name="server loop")

    async def connect(self, address: str | None = None) -> None:
        # Also used by the standard /connect command. The connection bar supplies
        # the name; never block the websocket reader on a console prompt.
        await self.connect_to(
            address or self.server_address or "",
            self.username or self._slot_name,
            self.password or "",
        )

    async def server_auth(self, password_requested: bool = False) -> None:
        self.auth = self.username
        if not self.auth:
            self.emit(p.Problem("name", "Enter a slot name before connecting."))
            return
        if password_requested and not self.password:
            self.emit(p.Problem("password", "This room needs a password. Enter it and connect again."))
            self.spawn(self.disconnect())
            return
        # The previous connection may have set self.game. Tracker auth must
        # always send the wildcard game so a different slot/game can connect.
        await self.send_connect(game="")

    def reset_session_state(self) -> None:
        reset = getattr(super(), "reset_session_state", None)
        if reset is not None:
            reset()
            return

        # Backport the session reset for 0.6.7, which keeps these across connections.
        self.locations_checked = set()
        self.locations_scouted = set()
        self.locations_info = {}
        self.items_received = []
        self.missing_locations = set()
        self.checked_locations = set()
        self.server_locations = set()
        self.finished_game = False
        self.ready = False
        self.stored_data = {}
        self.stored_data_notification_keys = set()
        self.current_energy_link_value = None

    def reset_server_state(self) -> None:
        super().reset_server_state()
        self.server_seed_name = None
        if not hasattr(CommonContext, "reset_session_state"):
            # 0.6.7 doesn't detect a change of seed/slot on auto-reconnect.
            # Discard stale data and subscriptions before the next connection.
            self.reset_session_state()

    async def disconnect(self, allow_autoreconnect: bool = False) -> None:
        self._invalidate()
        await super().disconnect(allow_autoreconnect)
        self.emit(p.Status("disconnected", "Disconnected"))

    async def connection_closed(self) -> None:
        self._invalidate()
        await super().connection_closed()
        self.game = ""
        room_ref, epoch = self._room, self._epoch
        if room_ref and not self.disconnected_intentionally:
            self._room_attempts += 1
            error = None
            if not self._room_ever_connected and self._room_attempts >= ROOM_START_ATTEMPTS:
                error = "The room didn't start; try again in a minute."
            else:
                try:
                    room = await asyncio.to_thread(resolve_room, room_ref)
                    if epoch != self._epoch:
                        return
                    self.server_address, self._tracker = room.address, room.tracker
                except WebHostError as exc:
                    error = str(exc)
            if epoch != self._epoch:
                return
            if error and not self._room_ever_connected:
                self.disconnected_intentionally = True
                self.emit(p.Status("error", error))
                return
        self.emit(
            p.Status(
                "disconnected",
                "Disconnected from the room; reconnecting when available."
                if not self.disconnected_intentionally and self.server_address
                else "Disconnected",
            )
        )

    def _invalidate(self) -> None:
        self._identified = False
        self.admin = False
        self.emit(p.AdminState(False))
        self.players.stop()
        self.emit(p.Players([], "Disconnected.", []))
        self._epoch += 1
        self._loaded = False
        self._race_known = False
        self._entrance_keys = ()
        self._applied_entrances = {}
        self._snapshot = None
        self.load_problem = None
        self.evaluation_error = None

    def handle_connection_loss(self, msg: str) -> None:
        self.admin = False
        self.emit(p.AdminState(False))
        self.emit(p.Status("disconnected", msg))

    def event_invalid_slot(self) -> None:
        self.emit(
            p.Problem(
                "invalid_slot",
                "The room has no slot with that name. Check the slot name and address.",
            )
        )
        self.spawn(self.disconnect())

    def event_invalid_game(self) -> None:
        self.emit(p.Problem("invalid_game", "The room rejected the requested game."))
        self.spawn(self.disconnect())

    def _detect_admin(self, text: str) -> None:
        if text.startswith("Login successful"):
            self.admin = True
            self.emit(p.AdminState(True))
        elif text.startswith(("You must first login", "Logout successful")):
            self.admin = False
            self.emit(p.AdminState(False))

    def on_print(self, args: dict[str, Any]) -> None:
        self._detect_admin(args["text"])
        self.emit(p.Printed([{"text": args["text"]}], "server"))

    def on_print_json(self, args: dict[str, Any]) -> None:
        # Resolve ids here: the UI must not import AP or the full data package.
        parts = copy.deepcopy(args["data"])
        for part in parts:
            part["text"] = self.rawjsontotextparser.handle_node(part)
            part["type"] = "text"
        self._detect_admin("".join(part["text"] for part in parts))
        self.emit(p.Printed(parts, args.get("type", "server")))

    def on_package(self, cmd: str, args: dict[str, Any]) -> None:
        if cmd == "RoomInfo":
            self.server_seed_name = args["seed_name"]
        elif cmd == "Connected":
            # CommonClient sets the team and slot before dispatching this package.
            assert self.slot is not None and self.team is not None
            assert self.server_address is not None and self.server_seed_name is not None
            self._invalidate()
            self._identified = True
            self._room_attempts = 0
            self._room_ever_connected = True
            self.game = self.slot_info[self.slot].game
            self._slot_name = self.slot_info[self.slot].name
            self._slot_data = copy.deepcopy(args.get("slot_data", {}))
            self._last_names = None
            saved = self.seed_store.load(self.server_seed_name, self.team, self.slot)
            self.ignored, self.manual, self.assignments = saved.ignored, saved.manual, saved.assignments
            self.emit(
                p.Connected(
                    self._input_address or self.server_address,
                    self._input_name or self._slot_name,
                    self.game,
                    self.slot,
                    self.team,
                    self.server_seed_name,
                    self.server_version.as_simple_string(),
                    self.generator_version.as_simple_string() if any(self.generator_version) else "",
                )
            )
            self.emit(p.Status("connected", f"Connected as {self._slot_name} ({self.game})"))
            self.set_notify("_read_race_mode")
            self._send_names()
            self.spawn(
                self._load(
                    self._epoch,
                    self._slot_name,
                    self.game,
                    copy.deepcopy(self._slot_data),
                    set(self.server_locations),
                    self.slot,
                    self.team,
                )
            )
        elif cmd in {"ReceivedItems", "RoomUpdate"}:
            self.runner.request_update()
        elif cmd == "DataPackage":
            self._send_names()
            self.runner.request_update()
        elif cmd in {"Retrieved", "SetReply"}:
            keys = args["keys"] if cmd == "Retrieved" else {args["key"]: args["value"]}
            if "_read_race_mode" in keys:
                self._race_known = True
                if self.stored_data.get("_read_race_mode"):
                    self.emit(p.Problem("race_mode", "Logic tracking is disabled during Race Mode."))
                    self.emit(p.SnapshotMsg([], self._counts(), "no", "unavailable"))
            self.players.on_slot_data(keys)
            if any(key.startswith("_read_item_name_groups_") for key in keys):
                self._send_names()
            if self._entrance_keys and any(key in keys for key in self._entrance_keys):
                # The snapshot job applies current entrance values on the same
                # worker, before evaluating. No world object crosses threads.
                self.runner.request_update()
            for key, value in keys.items():
                prefix = f"_read_hints_{self.team}_"
                if key.startswith(prefix):
                    self.players.on_hints(int(key[len(prefix) :]), value or [])
            if (
                any(key.startswith(("_read_slot_data_", "_read_client_status_", "_read_hints_")) for key in keys)
                or "_read_race_mode" in keys
            ):
                self.players.dirty = True
                self.runner.request_update()
            if self.hint_key in keys or "_read_race_mode" in keys:
                self.runner.request_update()
                self._send_hints()

    @property
    def hint_key(self) -> str:
        return f"_read_hints_{self.team}_{self.slot}"

    async def _load(
        self,
        epoch: int,
        name: str,
        game: str,
        slot_data: dict[str, Any],
        locations: set[int],
        slot: int,
        team: int,
        *,
        start_monitor: bool = True,
    ) -> None:
        # A previous connection's failure must not show as this slot's Players row while it loads.
        self.load_problem = None
        invalid = await self.logic.restore_assignments(dict(self.assignments))
        if epoch != self._epoch or self.slot is None:
            return
        for assigned_slot, yaml_name in invalid.items():
            self.assignments.pop(assigned_slot, None)
            self.emit(
                p.Problem(
                    "assignment",
                    f"YAML {yaml_name} assigned to {assigned_slot} is unavailable; using a matching YAML when present.",
                )
            )
        if start_monitor:
            self.players.start(self._room)
        try:
            result, keys = await self.logic.load(name, game, slot_data, locations, slot, team)
        except Exception as error:  # noqa: BLE001 — third-party tracker hooks may raise arbitrary exceptions.
            result = LoadResult(LoadProblem.generation_failed, f"Could not set up logic: {type(error).__name__}: {error}", False)
            keys = ()
        if epoch != self._epoch or self.slot is None:
            return
        self.load_problem = result
        if result.problem is not None:
            chosen = self.assignments.get(name, name)
            self.emit(
                p.Problem(result.problem.value, f"Logic setup for {name} ({game}, YAML: {chosen}) failed: {result.message}")
            )
            self.emit(p.SnapshotMsg([], self._counts(), "no", "unavailable"))
            self.players.dirty = True  # Show the failure as a row in Players.
            self.runner.request_update()
            return
        if result.location_mismatch:
            self.emit(p.Problem("location_mismatch", result.message))
        self._entrance_keys = keys
        if keys:
            self.set_notify(*keys)
        self._loaded = True
        self.players.dirty = True
        self.runner.request_update()

    def set_players_enabled(self, enabled: bool) -> None:
        """Players tab opened or closed. Closed means no tracker polling and no other-player logic."""
        if enabled == self.players.enabled:
            return
        self.players.enabled = enabled
        if not enabled:
            self.players.stop()
        elif self._identified:
            self.players.start(self._room)
        self._send_hints()  # Drop or restore other players' Logic labels.

    async def reload_logic(self) -> None:
        if self.slot is not None and self.team is not None and self.game is not None:
            self._loaded = False
            self._snapshot = None
            self.evaluation_error = None
            self.emit(p.SnapshotMsg([], self._counts(), "no", "unavailable"))
            self._entrance_keys = ()
            self._applied_entrances = {}
            await self._load(
                self._epoch,
                self._slot_name,
                self.game,
                copy.deepcopy(self._slot_data),
                set(self.server_locations),
                self.slot,
                self.team,
                start_monitor=False,
            )

    def _counts(self) -> dict[str, int]:
        return {
            "checked": len(self.checked_locations),
            "total": len(self.server_locations),
            "in_logic": 0,
            "glitched": 0,
            "hinted": 0,
            "stuck": 0,
        }

    async def update(self) -> None:
        snapshot_changed = False
        try:
            snapshot_changed = await self._update_snapshot()
        finally:
            players_changed = await self.players.update()
            if snapshot_changed or players_changed:
                self._send_hints()

    def pending_entrance_keys(self) -> tuple[str, ...]:
        return tuple(key for key in self._entrance_keys if key not in self.stored_data)

    async def _update_snapshot(self) -> bool:
        if not self._loaded or self.slot is None or not self._race_known or self.stored_data.get("_read_race_mode"):
            return False
        # Wait for all entrance keys; an evaluation before that can be wrong.
        if self.pending_entrance_keys():
            return False
        epoch = self._epoch
        name = self._slot_name
        items = [ReceivedItem(*item) for item in self.items_received]
        missing = set(self.missing_locations)
        hints = self.stored_data.get(self.hint_key) or []
        hinted = {hint["location"] for hint in hints if hint["finding_player"] == self.slot and not hint["found"]}
        entrances = [(key, copy.deepcopy(self.stored_data[key])) for key in self._entrance_keys]
        ignored, manual = set(self.ignored), list(self.manual)
        counts = self._counts()
        applied = self._applied_entrances

        def current() -> bool:
            return epoch == self._epoch and applied is self._applied_entrances and not self.stored_data.get("_read_race_mode")

        try:
            snap = await self.logic.evaluate(
                name, items, missing, ignored, manual, hinted, entrances, applied, count_excluded=self.count_excluded
            )
        except Exception as error:  # noqa: BLE001 — world rules can fail after a successful load.
            if not current():
                return False
            chosen = self.assignments.get(name, name)
            message = f"Logic evaluation for {name} ({self.game}, YAML: {chosen}) failed: {type(error).__name__}: {error}"
            if message == self.evaluation_error:
                return False
            self.evaluation_error = message
            self._snapshot = None
            self.emit(p.Problem("logic_error", message))
            self.emit(p.SnapshotMsg([], self._counts(), "no", "unavailable"))
            return True
        if not current():
            return False
        first = self._snapshot is None
        self._snapshot = snap
        self.evaluation_error = None
        counts.update(
            in_logic=snap.in_logic_count,
            glitched=snap.glitched_count,
            excluded=snap.excluded_count,
            ignored=snap.ignored_count,
            hinted=snap.hinted_in_logic,
            stuck=snap.stuck_count,
        )
        self.emit(
            p.SnapshotMsg(
                [asdict(entry) for entry in snap.entries],
                counts,
                snap.go_mode.value,
                out_of_logic=[asdict(entry) for entry in snap.out_of_logic],
            )
        )
        if first:
            self.emit(p.Printed([{"text": f"Logic ready for {name}. Reconstructed access rules are unvalidated."}], "tracker"))
        return True

    def _send_names(self) -> None:
        if not self.game or self.slot is None:
            return
        groups = self.stored_data.get(f"_read_item_name_groups_{self.game}") or {}
        msg = p.Names(
            sorted(set(self.item_names[self.game].values())),
            sorted(groups),
            sorted(set(self.location_names[self.game].values())),
            sorted(["/" + name for name in self.processor.commands] + list(SERVER_COMMANDS)),
        )
        if msg != self._last_names:
            self._last_names = msg
            self.emit(msg)

    def _can_edit_hint(self, hint: dict) -> bool:
        if self.slot is None or hint["found"]:
            return False
        recipient = hint["receiving_player"]
        slot = self.slot_info.get(recipient)
        return recipient == self.slot or (slot is not None and self.slot in slot.group_members)

    def _set_hint_status(self, message: p.SetHintStatus) -> None:
        try:
            status = HintStatus(message.status)
        except ValueError:
            return
        if self.slot is None or status == HintStatus.HINT_FOUND:
            return
        hints = self.stored_data.get(self.hint_key) or []
        hint = next((h for h in hints if h["location"] == message.location and h["finding_player"] == message.player), None)
        if hint is not None and self._can_edit_hint(hint):
            self.update_hint(message.location, message.player, status)

    def _send_hints(self) -> None:
        if self.slot is None:
            return
        snap = self._snapshot if not self.stored_data.get("_read_race_mode") else None
        rows = []
        for hint in self.stored_data.get(self.hint_key) or []:
            location, finder, receiver = (
                hint["location"],
                hint["finding_player"],
                hint["receiving_player"],
            )
            # Another player's location is labeled only when the Players monitor has evaluated their world.
            if hint["found"]:
                state = "Found"
            elif finder != self.slot:
                race = bool(self.stored_data.get("_read_race_mode"))
                state = (None if race else self.players.logic_state(finder, location)) or "Other world"
            else:
                state = "Not in logic" if snap else "Unknown"  # no snapshot yet, or race mode
            if not hint["found"] and finder == self.slot and snap:
                if location in snap.in_logic_ids:
                    state = "In logic"
                elif location in snap.glitched_ids:
                    state = "Glitched"
            rows.append(
                {
                    **hint,
                    "item_name": self.item_names.lookup_in_slot(hint["item"], receiver),
                    "location_name": self.location_names.lookup_in_slot(location, finder),
                    "player_name": self.player_names.get(receiver, str(receiver)),
                    "finder_name": self.player_names.get(finder, str(finder)),
                    "logic": state,
                    "can_edit_priority": self._can_edit_hint(hint),
                }
            )
        self.emit(p.Hints(rows))

    def persist_seed_data(self) -> None:
        if self.slot is not None and self.server_seed_name:
            self.seed_store.save(
                self.server_seed_name,
                cast(int, self.team),
                self.slot,
                SeedData(self.ignored, self.manual, self.assignments),
            )

    async def handle(self, message: p.Message) -> None:
        if isinstance(message, p.Connect):
            self.spawn(self.connect_to(message.address, message.name, message.password))
        elif isinstance(message, p.Disconnect):
            await self.disconnect()
        elif isinstance(message, p.Input):
            self.processor(message.text)
        elif isinstance(message, p.HintNextBest):
            self.spawn(self.players.hint_next_best(message.slot))
        elif isinstance(message, p.AssignYaml):
            self.spawn(self.players.assign(message.slot, message.yaml_name))
        elif isinstance(message, p.RequestSlotData):
            await self.players.request_slot_data(message)
        elif isinstance(message, p.PreviewSlotData):
            self.spawn(self.players.preview_slot_data(message))
        elif isinstance(message, p.SetPlayersEnabled):
            self.set_players_enabled(message.enabled)
        elif isinstance(message, p.SetHintStatus):
            self._set_hint_status(message)
        elif isinstance(message, p.Ignore):
            if message.location_id in self.server_locations:
                self.ignored.add(message.location_id)
                self.persist_seed_data()
                self.runner.request_update()
        elif isinstance(message, p.Shutdown):
            self.exit_event.set()
        else:
            raise p.ProtocolError("Unsupported session input")

    async def shutdown(self) -> None:
        self.disconnected_intentionally = True
        self._invalidate()
        await super().shutdown()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        if self.keep_alive_task is not None:
            self.keep_alive_task.cancel()
            await asyncio.gather(self.keep_alive_task, return_exceptions=True)
