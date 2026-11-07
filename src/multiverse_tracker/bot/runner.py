"""Headless multi-slot orchestration. No AP imports until start(), and no Qt."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Iterable
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast

from websockets.exceptions import ConnectionClosed

from multiverse_tracker.address import normalize
from multiverse_tracker.bot.admin import (
    AdminAuthError,
    AdminResult,
    AdminSession,
    hint_command,
)
from multiverse_tracker.bot.policy import (
    BkState,
    Observation,
    SlotRecord,
    confirm_grant,
    fail_grant,
    force_grant,
    reset_cooldown,
    step,
)
from multiverse_tracker.bot.presence import PresenceTracker
from multiverse_tracker.bot.ranking import rank
from multiverse_tracker.bot.settings import DEFAULTS, BkSettings
from multiverse_tracker.bot.store import BotStateStore, StateError
from multiverse_tracker.engine.snapshot import ReceivedItem
from multiverse_tracker.session import protocol as p
from multiverse_tracker.session.runner import LogicRunner

if TYPE_CHECKING:
    from NetUtils import NetworkItem

    from multiverse_tracker.bot.client import BotSlotClient
    from multiverse_tracker.engine.logic import LogicEngine


@dataclass(frozen=True)
class SlotView:
    opted_out: bool
    paused: bool
    ut_disabled: bool
    race_mode: bool
    goal_reached: bool
    beaten: bool
    safety_ok: bool


def is_eligible(view: SlotView) -> bool:
    # Whether the player is connected doesn't matter: a hint helps others fetch what a stuck player needs.
    return (
        not any(
            (
                view.opted_out,
                view.paused,
                view.ut_disabled,
                view.race_mode,
                view.goal_reached,
                view.beaten,
            )
        )
        and view.safety_ok
    )


@dataclass
class Slot:
    name: str
    client: BotSlotClient | None = None
    record: SlotRecord = field(default_factory=SlotRecord)
    snapshot: p.SnapshotMsg | None = None
    safety_ok: bool = True
    ut_disabled: bool = False
    connected: bool = False
    team: int | None = None
    number: int | None = None
    logic_failed: bool = False  # the last logic update raised; clears on the next success
    pending_flags: dict[str, bool] = field(default_factory=dict)  # host choices made before the slot's record could load


_grant_context: ContextVar[tuple[Slot, int, tuple[NetworkItem, ...], frozenset[int]] | None] = ContextVar(
    "mvt_grant_context", default=None
)


def _receivers(client: BotSlotClient) -> set[int | None]:
    """The slot plus its item-link groups. A linked item's hint names the group as its receiver."""
    groups = {number for number, info in client.slot_info.items() if client.slot in info.group_members}
    return {client.slot} | groups


def _is_new_hint(client: BotSlotClient, hint: dict[str, Any], item: int | None, seen: list[list[int]]) -> bool:
    return (
        hint["item"] == item
        and hint["receiving_player"] in _receivers(client)
        and [hint["finding_player"], hint["location"]] not in seen
    )


class BotRunner:
    def __init__(
        self,
        address: str,
        password: str,
        players_dir: Path | str,
        admin_slot: str | None = None,
        opt_out: Iterable[str] = frozenset(),
        store_dir: Path | str | None = None,
        on_event: Callable[[p.Message], None] = lambda event: None,
        settings: BkSettings = DEFAULTS,
        worlds_dirs: Iterable[Path | str] | None = None,
    ) -> None:
        if not password:
            raise AdminAuthError("An admin password is required.")
        self.address = normalize(address)
        self._password = password
        self.players_dir = Path(players_dir)
        self._admin_explicit = admin_slot is not None
        self._skipped: set[str] = set()
        self._announced = False
        self._slot_total = 0
        self._admin_lines = 0
        self.admin_slot = admin_slot
        self.opt_out = set(opt_out)
        self.settings = settings
        self.worlds_dirs = worlds_dirs
        from multiverse_tracker.paths import data_dir

        self.store_dir = Path(store_dir) if store_dir is not None else data_dir() / "bot"
        self.on_event = on_event
        self.slots: dict[str, Slot] = {}
        self.engine: LogicEngine | None = None
        self.store: BotStateStore | None = None
        self.seed: str | None = None
        self.presence = PresenceTracker("MVTBot")
        self.logic = LogicRunner(self._update_all, on_error=self.fail)
        self.admin_session = AdminSession(self._send_admin, password)
        self.failed = False
        self.running = False
        self.finished = asyncio.Event()
        self._start_task: asyncio.Task[Any] | None = None
        self._tick_task: asyncio.Task[None] | None = None
        self._grants: dict[str, asyncio.Task[None]] = {}
        self._published: dict[str, tuple[BkState, int]] = {}
        self._next_eligible: dict[str, float | None] = {}
        self._stop_task: asyncio.Task[None] | None = None

    def emit(self, event: p.Message) -> None:
        def clean(value: Any) -> Any:
            if isinstance(value, str):
                return value.replace(self._password, "[redacted]")
            if isinstance(value, list):
                return [clean(v) for v in value]
            if isinstance(value, dict):
                return {k: clean(v) for k, v in value.items()}
            return value

        self.on_event(type(event)(**clean(asdict(event))))

    def log(self, text: object) -> None:
        self.emit(p.BotLog(str(text)))

    def fail(self, error: BaseException | str) -> None:
        if self.failed:
            return
        self.failed = True
        self.log(f"Bot disabled: {error}")
        self.emit(p.BotStatus(False, "Bot disabled; see log."))
        self.finished.set()
        # Don't keep holding the slots and the state lock while disabled.
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return
        self._begin_stop()

    def _slot_failed(self, slot: Slot, error: BaseException) -> None:
        """One world's failure costs that slot its hints, not the whole room's."""
        if not slot.logic_failed and self._stop_task is None:
            self.log(f"{slot.name}: no hints until its logic works again: {error}")
        slot.logic_failed = True
        slot.snapshot = None

    async def start(self) -> None:
        if self.running:
            return
        self._start_task = asyncio.current_task()
        try:

            def bootstrap() -> tuple[LogicEngine, list[str], type[BotSlotClient], str]:
                from multiverse_tracker.ap.bootstrap import (
                    activate,
                    ensure_archipelago,
                    missing_worlds_message,
                    sync_worlds,
                )
                from multiverse_tracker.engine.logic import LogicEngine
                from multiverse_tracker.paths import data_dir
                from multiverse_tracker.settings import load

                data = data_dir()
                config = load(data / "settings.json")
                folders = config.worlds_dirs if self.worlds_dirs is None else self.worlds_dirs
                missing = sync_worlds([Path(path) for path in folders], data)
                activate(ensure_archipelago(data), data)
                from multiverse_tracker.bot.client import BotSlotClient

                engine = LogicEngine(self.players_dir)
                engine.prepare()
                return (
                    engine,
                    sorted(engine.slot_names()),
                    BotSlotClient,
                    missing_worlds_message(missing) if missing else "",
                )

            self.engine, names, client_class, worlds_problem = await self.logic.run(bootstrap)
            if worlds_problem:
                self.log(worlds_problem)
            if not names:
                raise ValueError(f"No usable player YAMLs in {self.players_dir}. Check worlds and YAML errors.")
            self.admin_slot = self.admin_slot or names[0]
            if self.admin_slot not in names:
                raise ValueError("The admin slot must have a YAML in the players folder.")
            self._slot_total = len(names)
            self.running = True
            self.emit(p.BotStatus(True, "Bot connecting"))
            for name in names:
                slot = self.slots[name] = Slot(name, record=SlotRecord())
                slot.client = client_class(self, name)
                await slot.client.connect_to(self.address, name, "")
            self._tick_task = asyncio.create_task(self._ticks(), name="BK ticks")
            self._start_task = None  # startup is over; a later stop must not cancel whoever called this
        except Exception as error:  # noqa: BLE001 — world startup failures disable the bot via redacted reporting.
            self._start_task = None
            self.fail(error)
            await self.stop()

    def client_event(self, name: str, event: p.Message) -> None:
        slot = self.slots[name]
        if isinstance(event, p.Connected):
            try:
                if self.seed is not None and event.seed != self.seed:
                    raise ValueError("Room seed changed; restart the bot to load the new seed safely.")
                if self.store is None:
                    self.seed = event.seed
                    self.store = BotStateStore(self.store_dir, self.seed)
                    self.store.acquire()
                slot.team, slot.number = event.team, event.slot
                slot.record = self.store.load(event.team, event.slot)
                for flag, value in slot.pending_flags.items():
                    setattr(slot.record, flag, value)
                if slot.pending_flags:
                    slot.pending_flags.clear()
                    self._save(slot)
                slot.connected = True
                slot.safety_ok = True
                slot.ut_disabled = False
                slot.snapshot = None
                slot.logic_failed = False
                self.log(f"{name}: connected")
                if (
                    not self._announced
                    and all(s.connected or s.name in self._skipped for s in self.slots.values())
                    and len(self.slots) == self._slot_total
                ):
                    self._announced = True
                    self.emit(p.BotStatus(True, "Bot running"))
            except Exception as error:  # noqa: BLE001 — any connection/state failure must disable grants safely.
                self.fail(error)
        elif isinstance(event, p.Status) and event.state == "disconnected":
            if slot.connected:
                # Only the admin connection hears Join and Part, so only its loss makes presence unknown.
                if name == self.admin_slot:
                    self.presence.reset()
                    self.admin_session.invalidate()
                slot.snapshot = None
                slot.connected = False
                slot.record.last_tick = None
                slot.record.was_eligible = False
                self.log(f"{name}: disconnected; websocket reconnect will retry without waking the room.")
        elif isinstance(event, p.SnapshotMsg):
            slot.snapshot = event
        elif isinstance(event, p.Problem):
            if event.kind != "race_mode":
                slot.safety_ok = False
            slot.ut_disabled = event.kind == "disabled"
            if event.kind == "invalid_slot":
                self._skipped.add(name)
                if not self._admin_explicit and self.admin_slot in self._skipped:
                    self.admin_slot = next(
                        (n for n in sorted(self.slots) if n not in self._skipped),
                        self.admin_slot,
                    )
                    self.admin_session.invalidate()
            self.log(f"{name}: {event.message}")
        elif isinstance(event, p.PasswordRequired):
            self.fail("The room requires a connection password; the admin password is not a room password.")

    def server_output(self, name: str, text: str, args: dict[str, Any]) -> None:
        if name != self.admin_slot:
            return
        client = cast("BotSlotClient", self.slots[name].client)
        kind = args.get("type")
        if kind == "Join" and args.get("team") == client.team:
            self.presence.on_join(args["slot"], args.get("tags", []))
        # The server lists the departing client's tags at the end of the text. A player's alias comes first.
        elif kind == "Part" and args.get("team") == client.team and self.presence.bot_tag not in text.rpartition("Client(")[2]:
            self.presence.on_part(args["slot"])
        # Everything else this connection hears also reaches the host's own session.
        own_admin_echo = (
            kind == "Chat"
            and args.get("slot") == client.slot
            and args.get("team") == client.team
            and str(args.get("message", "")).startswith("!admin")
        )
        if kind == "AdminCommandResult":
            self.admin_session.on_output(text)
            self._admin_lines += 1
            self.emit(p.BotAdminOutput(text))
        elif kind == "CommandResult" or own_admin_echo:
            # Login replies and the masked command echo. The server also broadcasts some
            # CommandResults, such as !players, so these stay out of the shared Console.
            self.admin_session.on_output(text)
            self.emit(p.BotLog(text))

    async def _send_admin(self, text: str) -> None:
        slot = self.slots.get(self.admin_slot)
        admin_client = cast("BotSlotClient", slot.client) if slot else None
        if not slot or not slot.connected or not admin_client or not admin_client.server:
            raise ConnectionError("Admin slot is disconnected")
        guard = _grant_context.get()
        if guard is not None and text.startswith("!admin /hint "):
            target, epoch, items, missing = guard
            client = target.client
            if (
                client is None
                or client._epoch != epoch
                or tuple(client.items_received) != items
                or frozenset(client.missing_locations) != missing
                or not self._observation(target).eligible
            ):
                raise ConnectionError("Grant cancelled because eligibility or logic inputs changed")
        await admin_client.send_msgs([{"cmd": "Say", "text": text}])

    async def admin(self, command: str) -> AdminResult:
        if self.failed:
            return AdminResult(False, "Bot is disabled")
        heard = self._admin_lines
        try:
            result = await self.admin_session.run(command)
        except AdminAuthError as error:
            self.fail(error)
            return AdminResult(False, "Admin authentication failed; no grants will be attempted.")
        except (OSError, ConnectionClosed):
            result = AdminResult(False, "Admin connection unavailable")
        # Lines the server sent were emitted as they arrived, so only a silent failure needs reporting.
        if not result.ok and heard == self._admin_lines:
            self.emit(p.BotAdminOutput(result.message))
        return result

    async def _update_all(self) -> None:
        for slot in list(self.slots.values()):
            try:
                await cast("BotSlotClient", slot.client).update()
            except Exception as error:  # noqa: BLE001 — isolate arbitrary world failures to this slot.
                self._slot_failed(slot, error)
            else:
                slot.logic_failed = False

    def _view(self, slot: Slot) -> SlotView:
        client, record = cast("BotSlotClient", slot.client), slot.record
        race = any(cast("BotSlotClient", s.client).stored_data.get("_read_race_mode") for s in self.slots.values())
        status_key = f"_read_client_status_{client.team}_{client.slot}"
        ready = (
            slot.connected
            and slot.snapshot is not None
            and client._loaded
            and client._race_known
            and status_key in client.stored_data
            and client.hint_key in client.stored_data
            and not self.failed
        )
        return SlotView(
            record.opted_out or slot.name in self.opt_out,
            record.paused,
            slot.ut_disabled,
            bool(race),
            client.stored_data.get(status_key, 30) == 30,
            bool(slot.snapshot and slot.snapshot.go_mode == "yes"),
            bool(ready and slot.safety_ok and not slot.logic_failed),
        )

    def _observation(self, slot: Slot) -> Observation:
        return Observation(
            slot.snapshot.counts["stuck"] if slot.snapshot else 0,
            len(cast("BotSlotClient", slot.client).checked_locations),
            is_eligible(self._view(slot)),
            time.time(),
        )

    def _save(self, slot: Slot) -> None:
        if self.store and self.store._lock is not None and slot.number is not None:
            try:
                self.store.save(cast(int, slot.team), slot.number, slot.record)
            except OSError as error:
                raise StateError("Bot state could not be saved.") from error

    async def _ticks(self) -> None:
        try:
            while self.running and not self.failed:
                for slot in list(self.slots.values()):
                    obs = self._observation(slot)
                    if slot.record.state == BkState.grant and slot.name not in self._grants and slot.connected:
                        client = cast("BotSlotClient", slot.client)
                        hints = client.stored_data.get(client.hint_key)
                        if hints is not None:
                            if any(
                                _is_new_hint(
                                    client,
                                    h,
                                    slot.record.pending_item,
                                    slot.record.pending_seen,
                                )
                                for h in hints
                            ):
                                confirm_grant(slot.record, obs)
                                self.log(f"{slot.name}: pending hint confirmed after restart")
                            else:
                                fail_grant(slot.record, obs, self.settings)
                    if step(slot.record, obs, self.settings):
                        self._schedule(slot, False)
                    self._save(slot)
                    await self._publish(slot, obs)
                self.emit(p.BotSlots(self.rows()))
                await asyncio.sleep(self.settings.tick_seconds)
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001 — background policy failures must disable grants safely.
            self.fail(error)

    def _schedule(self, slot: Slot, force: bool) -> asyncio.Task[None]:
        if slot.name in self._grants:
            return self._grants[slot.name]
        task = asyncio.create_task(self._grant(slot, force), name="BK grant")
        self._grants[slot.name] = task

        def done(finished: asyncio.Task[None]) -> None:
            self._grants.pop(slot.name, None)
            error = None if finished.cancelled() else finished.exception()
            if isinstance(error, StateError):
                self.fail(error)  # hint limits can't be trusted, for any slot
            elif error:
                self._slot_failed(slot, error)

        task.add_done_callback(done)
        return task

    async def grant_now(self, name: str) -> None:
        slot = self.slots[name]
        if self._observation(slot).eligible and force_grant(slot.record, self.settings):
            try:
                self._save(slot)
            except StateError as error:
                self.fail(error)
                return
            # The task's own callback handles any failure, and a stop may cancel it.
            await asyncio.gather(self._schedule(slot, True), return_exceptions=True)
        else:
            self.log(f"{name}: grant now blocked by safety, policy cap, or an active grant.")

    async def _grant(self, slot: Slot, force: bool) -> None:
        client, record = cast("BotSlotClient", slot.client), slot.record
        try:
            await client.update()
            obs = self._observation(slot)
            if not obs.eligible or (not force and obs.count > self.settings.threshold):
                # The player moved on, or the slot stopped being eligible. That's not a failed hint, so there's no penalty.
                record.state = BkState.stuck
                return
            old_hints = list(client.stored_data.get(client.hint_key) or [])
            receivers = _receivers(client)
            open_items = {h["item"] for h in old_hints if h["receiving_player"] in receivers and not h["found"]}
            items = [ReceivedItem(*item) for item in client.items_received]
            epoch = client._epoch
            missing = set(client.missing_locations)
            candidates = await self.logic.run(
                rank,
                cast("LogicEngine", self.engine),
                slot.name,
                items,
                missing,
                open_items,
                count_excluded=self.settings.count_excluded,
            )
            if (
                epoch != client._epoch
                or items != [ReceivedItem(*i) for i in client.items_received]
                or missing != client.missing_locations
            ):
                record.state = BkState.stuck
                return  # retry fresh data, without spending or a failed-attempt penalty
            for candidate in candidates[: self.settings.max_candidate_attempts]:
                obs = self._observation(slot)
                if (
                    not obs.eligible
                    or client._epoch != epoch
                    or missing != client.missing_locations
                    or items != [ReceivedItem(*i) for i in client.items_received]
                ):
                    break
                record.pending_item = candidate.item_id
                record.pending_seen = [[h["finding_player"], h["location"]] for h in old_hints if h["item"] == candidate.item_id]
                record.retry_after = time.time() + self.settings.cooldown_minutes * 60
                self._save(slot)  # durable intent before the network side effect
                token = _grant_context.set(
                    (
                        slot,
                        epoch,
                        tuple(client.items_received),
                        frozenset(client.missing_locations),
                    )
                )
                try:
                    result = await self.admin(hint_command(slot.name, candidate.item_id))
                finally:
                    _grant_context.reset(token)
                if self.failed:
                    break
                deadline = asyncio.get_running_loop().time() + self.settings.hint_confirm_seconds
                while slot.connected and client._epoch == epoch:
                    hints = client.stored_data.get(client.hint_key) or []
                    if any(_is_new_hint(client, h, candidate.item_id, record.pending_seen) for h in hints):
                        confirm_grant(record, self._observation(slot))
                        self._save(slot)
                        self.log(f"{slot.name}: hint granted — {candidate.reason()}")
                        return
                    if not result.ok or asyncio.get_running_loop().time() >= deadline:
                        break
                    await asyncio.sleep(0.05)
                if not slot.connected or client._epoch != epoch:
                    return  # reconcile durable intent on reconnect
            fail_grant(record, self._observation(slot), self.settings)
            self.log(f"{slot.name}: no hint delivered ({len(candidates)} candidates); will retry after the cooldown.")
        finally:
            self._save(slot)

    async def _publish(self, slot: Slot, obs: Observation) -> None:
        if not slot.connected or not self.store or self.failed:
            return
        r = slot.record
        next_at = None
        if r.state == BkState.cooldown:
            next_at = r.last_grant_at + self.settings.cooldown_minutes * 60
        elif r.state == BkState.stuck and obs.eligible:
            next_at = max(
                r.retry_after,
                int(obs.now + max(0, self.settings.stuck_minutes * 60 - r.stuck_seconds)),
            )
        self._next_eligible[slot.name] = next_at
        # A retry that finds nothing to hint passes through grant and moves the next time. Neither is a real change.
        state = BkState.stuck if r.state == BkState.grant else r.state
        # Set causes a server save, and saves count as room activity. Publish only when the state or the hint
        # count changes, because those need play to change again. An empty room must still be able to sleep.
        if self._published.get(slot.name) == (state, r.hints_used):
            return
        value = {
            "state": state.value,
            "hints_used": r.hints_used,
            "cap": self.settings.max_hints_per_slot,
            "next_eligible_at": next_at,
        }
        client = cast("BotSlotClient", slot.client)
        await client.send_msgs(
            [
                {
                    "cmd": "Set",
                    "key": client.bk_key,
                    "default": None,
                    "want_reply": False,
                    "operations": [{"operation": "replace", "value": value}],
                }
            ]
        )
        self._published[slot.name] = (state, r.hints_used)

    def rows(self) -> list[dict[str, Any]]:
        return [
            {
                "name": slot.name,
                "count": slot.snapshot.counts["stuck"] if slot.snapshot else None,
                "state": slot.record.state.value,
                "stuck_seconds": slot.record.stuck_seconds,
                "hints_used": slot.record.hints_used,
                "cap": self.settings.max_hints_per_slot,
                "next_eligible_at": self._next_eligible.get(slot.name),
                "presence": "connected" if self.presence.is_present(cast("BotSlotClient", slot.client).slot) else "not seen",
                "connected": slot.connected,
                "paused": slot.record.paused,
                "opted_out": slot.record.opted_out or slot.name in self.opt_out,
            }
            for slot in self.slots.values()
        ]

    def _set_flag(self, name: str, flag: Literal["paused", "opted_out"], value: bool) -> None:
        slot = self.slots[name]
        setattr(slot.record, flag, value)
        slot.record.was_eligible = False
        if slot.number is None:
            slot.pending_flags[flag] = value  # its saved record hasn't loaded yet
        self._save(slot)
        self.emit(p.BotSlots(self.rows()))

    def set_paused(self, name: str, value: bool) -> None:
        self._set_flag(name, "paused", value)

    def set_opted_out(self, name: str, value: bool) -> None:
        self._set_flag(name, "opted_out", value)

    def reset_cooldown(self, name: str) -> None:
        slot = self.slots[name]
        reset_cooldown(slot.record, self._observation(slot))
        self._save(slot)
        self.emit(p.BotSlots(self.rows()))

    def _begin_stop(self) -> asyncio.Task[None]:
        if self._stop_task is None:
            self._stop_task = asyncio.create_task(self._shutdown(), name="BK stop")
        return self._stop_task

    async def stop(self) -> None:
        await asyncio.shield(self._begin_stop())

    async def _shutdown(self) -> None:
        self.running = False
        if self._start_task and self._start_task is not asyncio.current_task() and not self._start_task.done():
            self._start_task.cancel()
            await asyncio.gather(self._start_task, return_exceptions=True)
        if self._tick_task:
            self._tick_task.cancel()
            await asyncio.gather(self._tick_task, return_exceptions=True)
        tasks = list(self._grants.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        for slot in self.slots.values():
            try:
                self._save(slot)
            except StateError as error:
                self.log(f"{slot.name}: {error}")
            await cast("BotSlotClient", slot.client).shutdown()
        await self.logic.close()
        if self.store:
            self.store.release()
        if not self.failed:
            self.emit(p.BotStatus(False, "Bot stopped"))  # keep the disabled message on screen
        self.finished.set()
