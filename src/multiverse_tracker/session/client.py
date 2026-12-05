"""Archipelago client for the desktop session, with no UI imports.

Activate the pinned source before importing this module. All world access runs
through LogicRunner, including loading and entrance callbacks.
"""

from __future__ import annotations

import asyncio
import copy
from collections.abc import Callable, Coroutine
from dataclasses import asdict, dataclass, field
from typing import Any, ClassVar
from urllib.parse import urlsplit

from CommonClient import CommonContext, server_loop
from NetUtils import HintStatus
from Utils import __version__ as AP_RUNTIME_VERSION

from multiverse_tracker.ap.logic import LogicService
from multiverse_tracker.engine.logic import LoadProblem, LoadResult, LogicEngine
from multiverse_tracker.engine.snapshot import Entry, ReceivedItem, Snapshot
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


def _entry_row(entry: Entry) -> dict[str, Any]:
    # Keep IPC group names independent of the numeric sort ranks.
    return {**asdict(entry), "group": entry.group.name}


@dataclass
class LogicState:
    """Your own slot's logic. Replaced whenever it's set up again, so work for an older setup can tell it's stale."""

    loaded: bool = False
    problem: LoadResult | None = None
    entrance_keys: tuple[str, ...] = ()
    # Only the logic worker touches this. Some entrance hooks append edges and must not run again for every item.
    applied_entrances: dict[str, Any] = field(default_factory=dict)
    snapshot: Snapshot | None = None
    evaluation_error: str | None = None


@dataclass
class ConnectionState:
    """What one connection knows. Replaced as a whole when it ends, so work for an older one can tell it's stale."""

    identified: bool = False  # Connected arrived.
    admin: bool = False
    race_known: bool = False
    slot_name: str = ""
    slot_data: dict[str, Any] = field(default_factory=dict)
    # This seed's saved choices, persisted with SeedStore.
    ignored: set[int] = field(default_factory=set)
    manual: list[str] = field(default_factory=list)
    assignments: dict[str, str] = field(default_factory=dict)
    logic: LogicState = field(default_factory=LogicState)


class SessionClient(CommonContext):
    extra_tags: ClassVar[frozenset[str]] = frozenset({"Tracker"})
    game = ""
    items_handling = 0b111
    command_processor = TrackerCommands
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
        self.connection = ConnectionState()
        self._tasks: set[asyncio.Task[Any]] = set()
        self._last_names: p.Names | None = None
        self.seed_store = SeedStore(data_dir() / "seeds.json")
        # What connect_to was given. A room URL is resolved again whenever its connection drops.
        self._input_address = ""
        self._input_name = ""
        self._room: RoomRef | None = None
        self.tracker = ""  # The room's WebHost tracker id.
        self._room_attempts = 0
        self._room_ever_connected = False
        self._reconnect_delay = self.starting_reconnect_delay
        # Upstream's keep_alive stays on. Pings are off, so its Bounce is the only way to notice a silently dropped
        # connection. A Bounce doesn't save, and saves are what count as room activity, so it can't keep a room awake.
        super().__init__()
        self.tags = self.tags | self.extra_tags  # 0.6.7 shares the base tag set between clients.
        self.processor = TrackerCommands(self)
        self.players = PlayersMonitor(self, self.logic)

    @property
    def race_mode(self) -> bool:
        return bool(self.stored_data.get("_read_race_mode"))

    @property
    def current_reconnect_delay(self) -> int:
        # Cold rooms can briefly advertise yesterday's nonzero port.
        if self._room and not self._room_ever_connected:
            return 1
        return self._reconnect_delay

    @current_reconnect_delay.setter
    def current_reconnect_delay(self, value: int) -> None:
        self._reconnect_delay = min(value, MAX_RECONNECT_SECONDS)

    def say(self, text: str, kind: str = "tracker") -> None:
        self.emit(p.Printed([{"text": text}], kind))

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
        self.tracker = ""
        connection = self.connection
        if self._room:
            self.emit(p.Status("connecting", "Waking room"))
            try:
                room = await asyncio.to_thread(resolve_room, self._room)
            except WebHostError as error:
                if connection is self.connection:
                    self.emit(p.Status("error", str(error)))
                return
            if connection is not self.connection:
                return
            address, self.tracker = room.address, room.tracker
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
            self.username or self.connection.slot_name,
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
        room_ref, connection = self._room, self.connection
        if room_ref and not self.disconnected_intentionally:
            self._room_attempts += 1
            error = None
            if not self._room_ever_connected and self._room_attempts >= ROOM_START_ATTEMPTS:
                error = "The room didn't start; try again in a minute."
            else:
                try:
                    room = await asyncio.to_thread(resolve_room, room_ref)
                    if connection is not self.connection:
                        return
                    self.server_address, self.tracker = room.address, room.tracker
                except WebHostError as exc:
                    error = str(exc)
            if connection is not self.connection:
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
        """Forget the current connection. Work still running for it will find it stale and drop its result."""
        self.connection = ConnectionState()
        self.emit(p.AdminState(False))
        self.players.stop()
        self.emit(p.Players([]))

    def handle_connection_loss(self, msg: str) -> None:
        self.connection.admin = False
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
            self.connection.admin = True
            self.emit(p.AdminState(True))
        elif text.startswith(("You must first login", "Logout successful")):
            self.connection.admin = False
            self.emit(p.AdminState(False))

    def on_print(self, args: dict[str, Any]) -> None:
        self._detect_admin(args["text"])
        self.emit(p.Printed([{"text": args["text"]}], "server"))

    def on_print_json(self, args: dict[str, Any]) -> None:
        # Resolve ids here: the UI must not import AP or the full data package. The parser also sets each part's color.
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
            self._on_connected(args)
        elif cmd in {"ReceivedItems", "RoomUpdate"}:
            self.runner.request_update()
        elif cmd == "DataPackage":
            self._send_names()
            self.runner.request_update()
        elif cmd in {"Retrieved", "SetReply"}:
            self._on_data_storage(args["keys"] if cmd == "Retrieved" else {args["key"]: args["value"]})

    def _on_connected(self, args: dict[str, Any]) -> None:
        # CommonClient sets the team and slot before dispatching this package.
        assert self.slot is not None and self.team is not None
        assert self.server_address is not None and self.server_seed_name is not None
        self._invalidate()
        connection = self.connection
        connection.identified = True
        self._room_attempts = 0
        self._room_ever_connected = True
        self.game = self.slot_info[self.slot].game
        connection.slot_name = self.slot_info[self.slot].name
        connection.slot_data = copy.deepcopy(args.get("slot_data", {}))
        saved = self.seed_store.load(self.server_seed_name, self.team, self.slot)
        connection.ignored, connection.manual, connection.assignments = saved.ignored, saved.manual, saved.assignments
        self._last_names = None
        self.emit(
            p.Connected(
                self._input_address or self.server_address,
                self._input_name or connection.slot_name,
                self.game,
                self.slot,
                self.team,
                self.server_seed_name,
                self.server_version.as_simple_string(),
                self.generator_version.as_simple_string() if any(self.generator_version) else "",
            )
        )
        self.emit(p.Status("connected", f"Connected as {connection.slot_name}"))
        self.set_notify("_read_race_mode")
        self._send_names()
        self.spawn(self._load(connection.logic))

    def _on_data_storage(self, keys: dict[str, Any]) -> None:
        race_key = "_read_race_mode" in keys
        if race_key:
            self.connection.race_known = True
            if self.race_mode:
                self.emit(p.Problem("race_mode", "Logic tracking is disabled during Race Mode."))
                self._send_logic_unavailable()
        if any(key.startswith("_read_item_name_groups_") for key in keys):
            self._send_names()
        # Entrance values are applied by the next evaluation, on the logic worker. No world object crosses threads.
        own_inputs = (self.hint_key, *self.connection.logic.entrance_keys)
        if self.players.on_data_storage(keys) or race_key or any(key in keys for key in own_inputs):
            self.runner.request_update()
        if race_key or self.hint_key in keys:
            self._send_hints()

    @property
    def hint_key(self) -> str:
        return f"_read_hints_{self.team}_{self.slot}"

    async def _load(self, logic: LogicState, *, start_monitor: bool = True) -> None:
        """Set up your own slot's logic, unless `logic` is replaced while it runs."""
        connection, game = self.connection, self.game
        if logic is not connection.logic or self.slot is None or self.team is None or not game:
            return
        name, slot, team = connection.slot_name, self.slot, self.team
        slot_data, locations = copy.deepcopy(connection.slot_data), set(self.server_locations)
        invalid = await self.logic.restore_assignments(dict(connection.assignments))
        if logic is not self.connection.logic:
            return
        for assigned_slot, yaml_name in invalid.items():
            connection.assignments.pop(assigned_slot, None)
            self.emit(
                p.Problem(
                    "assignment",
                    f"YAML {yaml_name} assigned to {assigned_slot} is unavailable; using a matching YAML when present.",
                )
            )
        if start_monitor:
            self.players.start(self._room, self.tracker)
        try:
            result, keys = await self.logic.load(name, game, slot_data, locations, slot, team)
        except Exception as error:  # noqa: BLE001 — third-party tracker hooks may raise arbitrary exceptions.
            result = LoadResult(LoadProblem.generation_failed, f"Could not set up logic: {type(error).__name__}: {error}", False)
            keys = ()
        if logic is not self.connection.logic:
            return
        logic.problem = result
        if result.problem is not None:
            chosen = connection.assignments.get(name, name)
            self.emit(
                p.Problem(result.problem.value, f"Logic setup for {name} ({game}, YAML: {chosen}) failed: {result.message}")
            )
            self._send_logic_unavailable()
            self.runner.request_update()  # Show the failure as a row in Players.
            return
        if result.location_mismatch:
            self.emit(p.Problem("location_mismatch", result.message))
        logic.entrance_keys = keys
        if keys:
            self.set_notify(*keys)
        logic.loaded = True
        self.runner.request_update()

    def set_players_enabled(self, enabled: bool) -> None:
        """Players tab opened or closed. Closed means no tracker polling and no other-player logic."""
        if enabled == self.players.enabled:
            return
        self.players.enabled = enabled
        if not enabled:
            self.players.stop()
        elif self.connection.identified:
            self.players.start(self._room, self.tracker)
        self._send_hints()  # Drop or restore other players' Logic labels.

    async def reload_logic(self) -> None:
        """Set up your own slot's logic again, after its YAML assignment changed."""
        if self.slot is not None and self.connection.identified:
            self.connection.logic = logic = LogicState()
            self._send_logic_unavailable()
            await self._load(logic, start_monitor=False)

    def _counts(self) -> dict[str, int]:
        return {
            "checked": len(self.checked_locations),
            "total": len(self.server_locations),
            "in_logic": 0,
            "glitched": 0,
            "hinted": 0,
            "stuck": 0,
        }

    def _send_logic_unavailable(self) -> None:
        self.emit(p.SnapshotMsg([], self._counts(), "no", logic_available=False))

    async def update(self) -> None:
        snapshot_changed = False
        try:
            snapshot_changed = await self._update_snapshot()
        finally:
            players_changed = await self.players.update()
            if snapshot_changed or players_changed:
                self._send_hints()

    def pending_entrance_keys(self) -> tuple[str, ...]:
        return tuple(key for key in self.connection.logic.entrance_keys if key not in self.stored_data)

    async def _update_snapshot(self) -> bool:
        connection = self.connection
        logic = connection.logic
        if not logic.loaded or self.slot is None or not connection.race_known or self.race_mode:
            return False
        # Wait for all entrance keys; an evaluation before that can be wrong.
        if self.pending_entrance_keys():
            return False
        name = connection.slot_name
        hints = self.stored_data.get(self.hint_key) or []
        counts = self._counts()
        try:
            snap = await self.logic.evaluate(
                name,
                [ReceivedItem(*item) for item in self.items_received],
                set(self.missing_locations),
                ignored=set(connection.ignored),
                manual=list(connection.manual),
                hinted={hint["location"] for hint in hints if hint["finding_player"] == self.slot and not hint["found"]},
                entrances=[(key, copy.deepcopy(self.stored_data[key])) for key in logic.entrance_keys],
                applied=logic.applied_entrances,
            )
        except Exception as error:  # noqa: BLE001 — world rules can fail after a successful load.
            if logic is not self.connection.logic or self.race_mode:
                return False
            chosen = connection.assignments.get(name, name)
            message = f"Logic evaluation for {name} ({self.game}, YAML: {chosen}) failed: {type(error).__name__}: {error}"
            if message == logic.evaluation_error:
                return False
            logic.evaluation_error = message
            logic.snapshot = None
            self.emit(p.Problem("logic_error", message))
            self._send_logic_unavailable()
            return True
        if logic is not self.connection.logic or self.race_mode:
            return False
        first = logic.snapshot is None
        logic.snapshot = snap
        logic.evaluation_error = None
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
                [_entry_row(entry) for entry in snap.entries],
                counts,
                snap.go_mode.value,
                out_of_logic=[_entry_row(entry) for entry in snap.out_of_logic],
            )
        )
        if first:
            self.say(f"Logic ready for {name}.")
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
        race = self.race_mode
        snap = None if race else self.connection.logic.snapshot
        rows = []
        for hint in self.stored_data.get(self.hint_key) or []:
            location, finder, receiver = hint["location"], hint["finding_player"], hint["receiving_player"]
            if hint["found"]:
                state = "Found"
            elif finder == self.slot:
                state = snap.logic_label(location) if snap else "Unknown"  # No snapshot yet, or race mode.
            else:
                # Another player's location is labeled only when the Players monitor has evaluated their world.
                state = (None if race else self.players.logic_state(finder, location)) or "Other world"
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
        connection = self.connection
        if connection.identified and self.slot is not None and self.team is not None and self.server_seed_name:
            self.seed_store.save(
                self.server_seed_name,
                self.team,
                self.slot,
                SeedData(connection.ignored, connection.manual, connection.assignments),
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
                self.connection.ignored.add(message.location_id)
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
