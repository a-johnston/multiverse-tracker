"""Stock AP slot observer. Imported only after activation; no desktop state or IPC."""

from __future__ import annotations

import asyncio
import copy
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from CommonClient import CommonContext, server_loop

from multiverse_tracker.ap.runtime import Hint, SlotObservation
from multiverse_tracker.engine.snapshot import ReceivedItem

if TYPE_CHECKING:
    from multiverse_tracker.ap.stock import StockRuntime


class SlotObserver(CommonContext):
    game = ""
    items_handling = 7

    def __init__(self, owner: StockRuntime, name: str) -> None:
        self.owner, self.name = owner, name
        self.revision = 0
        self.epoch = 0
        self.loaded = False
        self.entrance_keys: tuple[str, ...] = ()
        self.applied: dict[str, Any] = {}
        self.tasks: set[asyncio.Task[Any]] = set()
        self.view = SlotObservation(name, "", 0, 0, 0)
        self._delay = 5
        super().__init__()
        self.tags = {*self.tags, "Tracker", "MVTBot"}
        self.username = name
        self.password = owner.config.room_password

    @property
    def current_reconnect_delay(self) -> int:
        return self._delay

    @current_reconnect_delay.setter
    def current_reconnect_delay(self, value: int) -> None:
        self._delay = min(value, 300)

    @property
    def hint_key(self) -> str:
        return f"_read_hints_{self.team}_{self.slot}"

    @property
    def status_key(self) -> str:
        return f"_read_client_status_{self.team}_{self.slot}"

    def spawn(self, coroutine) -> None:
        task = asyncio.create_task(coroutine)
        self.tasks.add(task)

        def done(finished):
            self.tasks.discard(finished)
            if not finished.cancelled() and (error := finished.exception()) is not None:
                self.problem(str(error))

        task.add_done_callback(done)

    def problem(self, text: str) -> None:
        self.view = replace(self.view, ready=False, problem=text)
        self.owner.output("log", f"{self.name}: {text}")
        self.owner.changed()

    async def start(self) -> None:
        self.server_address = self.owner.config.address
        self.disconnected_intentionally = False
        self.server_task = asyncio.create_task(server_loop(self, self.server_address))

    async def server_auth(self, password_requested: bool = False) -> None:
        if password_requested and not self.password:
            self.problem("Room password required; stop and enter it in the Bot tab.")
            self.disconnected_intentionally = True
            return
        self.auth = self.name
        await self.send_connect(game="")

    def invalidate(self) -> None:
        self.epoch += 1
        self.revision += 1
        self.loaded = False
        self.view = replace(self.view, revision=self.revision, connected=False, ready=False, count=None)
        self.owner.changed()
        if self.name == self.owner.admin_slot:
            self.owner.admin_session.invalidate()

    async def disconnect(self, allow_autoreconnect: bool = False) -> None:
        self.invalidate()
        await super().disconnect(allow_autoreconnect)

    async def connection_closed(self) -> None:
        self.invalidate()
        await super().connection_closed()
        self.game = ""

    def handle_connection_loss(self, msg: str) -> None:
        self.problem(msg)

    def event_invalid_slot(self) -> None:
        self.problem("The room has no matching slot; check the YAML name.")
        self.spawn(self.disconnect())

    def event_invalid_game(self) -> None:
        self.problem("The room rejected the requested game.")
        self.spawn(self.disconnect())

    def on_print_json(self, args: dict[str, Any]) -> None:
        self.owner.server_output(self, self.rawjsontotextparser(copy.deepcopy(args["data"])), args)

    def on_print(self, args: dict[str, Any]) -> None:
        self.owner.server_output(self, args["text"], {"type": "CommandResult"})

    def on_package(self, cmd: str, args: dict[str, Any]) -> None:
        if cmd == "Connected":
            self.invalidate()
            assert self.slot is not None and self.team is not None and self.server_seed_name is not None
            self.game = self.slot_info[self.slot].game
            self.entrance_keys, self.applied = (), {}
            # CommonContext retains storage on reconnect. Never reconcile a hint
            # against the previous connection's hints/status/race/entrances.
            self.stored_data.clear()
            self.view = SlotObservation(self.name, self.server_seed_name, self.team, self.slot, self.revision, connected=True)
            self.set_notify("_read_race_mode", self.hint_key, self.status_key)
            self.spawn(self.load(copy.deepcopy(args.get("slot_data", {})), self.epoch))
        elif cmd in {"ReceivedItems", "RoomUpdate", "Retrieved", "SetReply", "DataPackage"}:
            self.revision += 1
            self.view = replace(self.view, revision=self.revision, ready=False)
            self.owner.dirty.add(self.name)
            self.owner.worker.request_update()
        self.owner.changed()

    async def load(self, data: dict, epoch: int) -> None:
        game, number, team, locations = self.game, self.slot, self.team, set(self.server_locations)
        assert game is not None

        def work():
            engine = self.owner.engine
            assert engine is not None
            result = engine.load_slot(self.name, game, data, locations, slot_number=number)
            keys, reconstruction = (), "unavailable"
            if result.problem is None:
                world = engine.world(self.name)
                reconstruction = "slot data" if getattr(world, "ut_can_gen_without_yaml", False) else "YAML approximation"
                if callable(getattr(world, "reconnect_found_entrances", None)):
                    raw = getattr(world, "found_entrances_datastorage_key", ()) or ()
                    keys = (raw,) if isinstance(raw, str) else tuple(raw)
                    keys = tuple(key.format(player=number, team=team) for key in keys)
            return result, keys, reconstruction

        result, keys, reconstruction = await self.owner.worker.run(work)
        if epoch != self.epoch:
            return
        self.view = replace(
            self.view,
            disabled=result.problem is not None and result.problem.value == "disabled",
            mismatch=result.location_mismatch,
            reconstruction=reconstruction,
            problem=result.message,
        )
        if result.problem:
            self.problem(result.message)
            return
        self.loaded = True
        self.entrance_keys = keys
        if keys:
            self.set_notify(*keys)
        self.owner.dirty.add(self.name)
        self.owner.worker.request_update()

    def hints(self) -> tuple[Hint, ...]:
        return tuple(
            Hint(h["item"], h["finding_player"], h["location"], h["receiving_player"], h["found"])
            for h in self.stored_data.get(self.hint_key) or []
        )

    def receivers(self) -> frozenset[int]:
        if self.slot is None:
            return frozenset()
        return frozenset({self.slot} | {n for n, info in self.slot_info.items() if self.slot in info.group_members})

    def can_evaluate(self) -> bool:
        return bool(
            self.loaded
            and self.slot is not None
            and self.server is not None
            and all(key in self.stored_data for key in ("_read_race_mode", self.hint_key, self.status_key, *self.entrance_keys))
        )

    async def update(self) -> None:
        race = bool(self.stored_data.get("_read_race_mode"))
        self.view = replace(self.view, race=race, hints=self.hints(), receivers=self.receivers())
        if not self.can_evaluate() or race:
            self.view = replace(self.view, ready=False, count=None)
            self.owner.changed()
            return
        revision, epoch = self.revision, self.epoch
        items = [ReceivedItem(*item) for item in self.items_received]
        missing = set(self.missing_locations)
        entrances = [(key, copy.deepcopy(self.stored_data[key])) for key in self.entrance_keys]
        applied = self.applied

        def work():
            engine = self.owner.engine
            assert engine is not None
            for key, value in entrances:
                if key not in applied or applied[key] != value:
                    original = copy.deepcopy(value)
                    engine.apply_found_entrances(self.name, key, value)
                    applied[key] = original
            return engine.evaluate(self.name, items, missing)

        try:
            snapshot = await self.owner.worker.run(work)
        except Exception as error:  # noqa: BLE001 — an arbitrary world's failure must spare other slots.
            if epoch == self.epoch:
                self.problem(f"Logic unavailable: {error}")
            return
        if epoch != self.epoch or revision != self.revision or self.stored_data.get("_read_race_mode"):
            return
        self.view = replace(
            self.view,
            ready=True,
            count=snapshot.stuck_count,
            goal=self.stored_data[self.status_key] == 30,
            beaten=snapshot.go_mode.value == "yes",
            problem="" if not self.view.mismatch else self.view.problem,
        )
        self.owner.changed()

    async def close(self) -> None:
        self.disconnected_intentionally = True
        self.username, self.server_address = None, ""
        self.invalidate()
        # CommonContext.shutdown waits for server_loop, but cannot close a socket
        # that is still being opened. Cancel that task too, so Stop during connect
        # cannot wait forever for a server reader that just became connected.
        if self.server_task is not None:
            self.server_task.cancel()
            await asyncio.gather(self.server_task, return_exceptions=True)
        await super().shutdown()
        if self.tasks:
            await asyncio.gather(*self.tasks, return_exceptions=True)
        if self.keep_alive_task:
            self.keep_alive_task.cancel()
            await asyncio.gather(self.keep_alive_task, return_exceptions=True)
