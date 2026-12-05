"""Read-only progress monitor and explicit admin hint requests on the main connection."""

from __future__ import annotations

import asyncio
import copy
import json
import shlex
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from multiverse_tracker.ap.logic import PreviewProgress
from multiverse_tracker.engine.snapshot import ReceivedItem
from multiverse_tracker.session import protocol as p
from multiverse_tracker.webhost import Get, PlayerProgress, RoomRef, WebHostError, fetch_progress, fetch_totals, http_get

if TYPE_CHECKING:
    from multiverse_tracker.ap.logic import LogicService
    from multiverse_tracker.engine.snapshot import Snapshot
    from multiverse_tracker.session.client import SessionClient


def hint_command(player: str, item_id: int) -> str:
    return f"!admin /hint {shlex.quote(player)} {int(item_id)}"


def _key_slot(key: str, prefix: str) -> int | None:
    """The slot number ending a data storage key with this prefix."""
    rest = key.removeprefix(prefix)
    return int(rest) if rest != key and rest.isdigit() else None


@dataclass
class MonitorState:
    """What the monitor knows about one room. Replaced as a whole by start() and stop(), so work for an
    older room can tell it's stale."""

    room: RoomRef | None = None
    tracker: str = ""
    progress: dict[int, PlayerProgress] = field(default_factory=dict)
    totals: dict[int, int] | None = None
    hints: dict[int, list[dict]] = field(default_factory=dict)
    pending: dict[int, set[int]] = field(default_factory=dict)  # Requested hint items not yet seen in a slot's hints.
    rows: dict[int, dict] = field(default_factory=dict)
    metadata: dict[int, dict] = field(default_factory=dict)
    failures: dict[int, str] = field(default_factory=dict)  # Kept until reassignment or reconnect.
    snapshots: dict[int, Snapshot] = field(default_factory=dict)
    yaml_names: list[str] = field(default_factory=list)
    yaml_matches: set[str] | None = None  # Slot names with a YAML; None until the catalog is read.
    dirty: set[int] = field(default_factory=set)  # Other players to evaluate on the next update.
    outage_reported: bool = False
    slot_data_requests: dict[int, int] = field(default_factory=dict)  # Server slot -> dialog request.


class PlayersMonitor:
    def __init__(self, client: SessionClient, logic: LogicService, get: Get = http_get, interval: float = 65.0):
        self.client, self.logic, self.get, self.interval = client, logic, get, interval
        self.state = MonitorState()
        # The Players tab being closed turns all of this off: no tracker polling, no other-player logic.
        self.enabled = True
        self._task: asyncio.Task | None = None
        self._hint_lock = asyncio.Lock()

    def start(self, room: RoomRef | None, tracker: str = "") -> None:
        self.stop()
        if not self.enabled:
            return
        self.state = MonitorState(room, tracker)
        self._emit()
        self._task = self.client.spawn(self._run())

    def stop(self) -> None:
        if self._task:
            self._task.cancel()
            self._task = None
        self.state = MonitorState()

    def mark_dirty(self, slots: Iterable[int] | None = None) -> None:
        """Evaluate these players again on the next update; every player when slots is None."""
        self.state.dirty.update(self._roster() if slots is None else slots)

    def logic_state(self, finder: int, location: int) -> str | None:
        """In-logic label for another player's hinted location, or None when that player's logic isn't known."""
        snap = self.state.snapshots.get(finder)
        return snap.logic_label(location) if snap else None

    def _emit(self) -> None:
        self.client.emit(p.Players(list(self.state.rows.values()), list(self.state.yaml_names)))

    def _roster(self) -> dict[int, Any]:
        room, own = self.state.room, self.client.slot
        return {
            slot: info
            for slot, info in self.client.slot_info.items()
            if slot > 0 and info.type == 1 and (room is not None or slot == own)
        }

    def _has_yaml(self, name: str) -> bool:
        return name in (self.state.yaml_matches or ()) or name in self.client.connection.assignments

    async def _subscribe(self) -> None:
        state = self.state
        names, matches = await self.logic.yaml_catalog()
        if state is not self.state:
            return
        state.yaml_names, state.yaml_matches = names, matches
        self.mark_dirty()
        self.client.runner.request_update()
        team = self.client.team
        slots = [slot for slot, info in self._roster().items() if slot == self.client.slot or self._has_yaml(info.name)]
        keys = [key for slot in slots for key in (f"_read_hints_{team}_{slot}", f"_read_client_status_{team}_{slot}")]
        if keys:
            self.client.set_notify(*keys)
        if slots:
            await self.client.send_msgs([{"cmd": "Get", "keys": [f"_read_slot_data_{slot}" for slot in slots]}])

    async def _run(self) -> None:
        await self._subscribe()
        while self.state.room:
            await self._poll()
            await asyncio.sleep(self.interval)

    async def _poll(self) -> None:
        state, team = self.state, self.client.team
        if state.room is None or team is None:
            return
        try:
            totals = state.totals
            if totals is None:
                totals = await asyncio.to_thread(fetch_totals, state.room.base, state.tracker, team, self.get)
            progress = await asyncio.to_thread(fetch_progress, state.room.base, state.tracker, team, self.get)
        except WebHostError as error:
            if state is self.state and not state.outage_reported:
                self.client.say(f"Tracker unavailable ({error}); retrying.")
                state.outage_reported = True
            return
        if state is not self.state:
            return
        changed = {slot for slot in progress.keys() | state.progress.keys() if progress.get(slot) != state.progress.get(slot)}
        if totals != state.totals:
            changed.update(self._roster())
        state.totals, state.progress, state.outage_reported = totals, progress, False
        if changed:
            self.mark_dirty(changed)
            self.client.runner.request_update()

    def on_hints(self, slot: int, hints: list[dict]) -> None:
        state = self.state
        state.hints[slot] = hints
        seen = {hint["item"] for hint in hints if hint["receiving_player"] == slot}
        state.pending.setdefault(slot, set()).difference_update(seen)
        state.dirty.add(slot)

    def on_data_storage(self, values: Mapping[str, Any]) -> bool:
        """Take in data storage values. Returns whether a player needs evaluating again."""
        team, state = self.client.team, self.state
        changed = False
        for key, value in values.items():
            if (slot := _key_slot(key, f"_read_hints_{team}_")) is not None:
                self.on_hints(slot, value or [])
            elif (slot := _key_slot(key, f"_read_client_status_{team}_")) is not None:
                state.dirty.add(slot)
            elif (slot := _key_slot(key, "_read_slot_data_")) is not None:
                state.dirty.add(slot)
                if (request := state.slot_data_requests.pop(slot, None)) is not None:
                    self._send_slot_data(slot, request)
            else:
                continue
            changed = True
        return changed

    def _race_blocked(self) -> bool:
        if not self.client.race_mode:
            return False
        self.state.rows.clear()
        self.state.snapshots.clear()
        self._emit()
        return True

    def _row(self, slot: int, info: Any, state: str, options: str = "", *, snap: Snapshot | None = None) -> dict:
        progress = self.state.progress.get(slot)
        meta = self.state.metadata.get(slot, {})
        own = slot == self.client.slot
        checked = len(self.client.checked_locations) if own else len(progress.checked) if progress is not None else None
        total = len(self.client.server_locations) if own else (self.state.totals or {}).get(slot)
        in_logic = glitched = excluded = ignored = None
        if snap is not None:
            in_logic = snap.in_logic_count
            glitched = snap.glitched_count
            excluded = snap.excluded_count
            ignored = snap.ignored_count
            goal = self.client.stored_data.get(f"_read_client_status_{self.client.team}_{slot}") == 30
            state = "Goal" if goal else "BK" if snap.stuck_count == 0 else "Going"
            if total is None:
                total = len(meta["locations"])
        return {
            "slot": slot,
            "name": info.name,
            "game": info.game,
            "yaml": meta.get("yaml", "") if snap is not None else "",
            "options": meta.get("options", "") if snap is not None else options,
            "in_logic": in_logic,
            "glitched": glitched,
            "excluded": excluded,
            "ignored": ignored,
            "checked": checked,
            "total": total,
            "last_check": progress.last_check.timestamp() if progress and progress.last_check else None,
            "state": state,
            "assigned": self.client.connection.assignments.get(info.name, info.name),
            "can_hint": snap is not None and progress is not None,
        }

    def _fail(self, slot: int, info: Any, message: str) -> None:
        assigned = self.client.connection.assignments.get(info.name, info.name)
        self.state.failures[slot] = message
        self.state.metadata.pop(slot, None)
        self.state.snapshots.pop(slot, None)
        self.state.rows[slot] = self._row(slot, info, "Error", message)
        self.client.emit(p.Problem("player_logic", f"{info.name} ({info.game}, YAML: {assigned}): {message}"))

    async def update(self) -> bool:
        """Refresh your own row, and evaluate other players whose progress or room data changed.

        Returns whether any player was marked to evaluate again, which can change Hints labels.
        """
        state, team, connection = self.state, self.client.team, self.client.connection
        if state.yaml_matches is None or not connection.race_known or team is None:
            return False
        if self._race_blocked():
            return True
        dirty, state.dirty = state.dirty, set()
        previous = state.rows.copy()
        for slot, info in self._roster().items():
            own = slot == self.client.slot
            if not own and slot not in dirty:
                continue
            name = info.name
            assigned = connection.assignments.get(name, name)
            progress = state.progress.get(slot)
            key = f"_read_slot_data_{slot}"
            logic = connection.logic
            if not own and not self._has_yaml(name):
                state.rows[slot] = self._row(slot, info, "No YAML", "Right-click this row and choose Assign YAML.")
                continue
            if not own and (progress is None or key not in self.client.stored_data):
                state.rows[slot] = self._row(slot, info, "Waiting", "Waiting for tracker progress or slot data.")
                continue
            if own and not logic.loaded:
                state.rows[slot] = (
                    self._row(slot, info, "Error", logic.problem.message)
                    if logic.problem and logic.problem.problem
                    else self._row(slot, info, "Waiting", "Loading your world.")
                )
                continue
            if own and logic.evaluation_error:
                state.rows[slot] = self._row(slot, info, "Error", logic.evaluation_error)
                continue
            if slot in state.failures:
                state.rows[slot] = self._row(slot, info, "Error", state.failures[slot])
                continue
            stage = "reading world details"
            try:
                if slot not in state.metadata:
                    if not own:
                        stage = "world setup"
                        result, _ = await self.logic.load(name, info.game, self.client.stored_data[key] or {}, None, slot, team)
                        if state is not self.state or self._race_blocked():
                            return True
                        if result.problem is not None:
                            self._fail(slot, info, f"World setup failed: {result.message}")
                            continue
                    stage = "reading world details"
                    meta = await self.logic.player_metadata(name, assigned)
                    if state is not self.state or self._race_blocked():
                        return True
                    state.metadata[slot] = meta
                if own:
                    waiting = "Waiting for live logic."
                    if logic.snapshot is None and (keys := self.client.pending_entrance_keys()):
                        waiting = f"Waiting for entrance data: {', '.join(keys)}."
                    state.rows[slot] = self._row(slot, info, "Waiting", waiting, snap=logic.snapshot)
                elif progress is not None:
                    stage = "logic evaluation"
                    hints = state.hints.get(slot, [])
                    snap = await self.logic.evaluate(
                        name,
                        list(progress.received),
                        set(state.metadata[slot]["locations"] - progress.checked),
                        hinted={h["location"] for h in hints if h["finding_player"] == slot and not h["found"]},
                    )
                    if state is not self.state or self._race_blocked():
                        return True
                    state.snapshots[slot] = snap
                    state.rows[slot] = self._row(slot, info, "Waiting", snap=snap)
            except Exception as error:  # noqa: BLE001 — one broken apworld must not stop other players.
                if state is not self.state:
                    return False
                self._fail(slot, info, f"{stage.capitalize()} failed: {type(error).__name__}: {error}")
        if dirty or state.rows != previous:
            self._emit()
        return bool(dirty)

    def _slot_data_error(self, slot: int) -> str:
        if not self.enabled or self.client.slot is None or slot not in self._roster():
            return "That slot isn't in the current Players view."
        if not self.client.connection.race_known:
            return "Waiting for the room's Race Mode status."
        if self.client.race_mode:
            return "Slot data previews are disabled during Race Mode."
        return ""

    def _slot_values(self, slot: int) -> dict | None:
        if slot == self.client.slot:
            data = self.client.connection.slot_data
        else:
            data = self.client.stored_data.get(f"_read_slot_data_{slot}")
        return data if isinstance(data, dict) else None

    def _send_slot_data(self, slot: int, request: int) -> None:
        error = self._slot_data_error(slot)
        values = None if error else self._slot_values(slot)
        if not values and not error:
            error = "This slot did not publish any slot data."
        self.client.emit(p.SlotData(request, values or {}, error))

    async def request_slot_data(self, message: p.RequestSlotData) -> None:
        slot = message.slot
        key = f"_read_slot_data_{slot}"
        if self._slot_data_error(slot) or slot == self.client.slot or key in self.client.stored_data:
            self._send_slot_data(slot, message.request)
            return
        # Fetch even when the normal monitor skipped this slot because no YAML matched.
        self.state.slot_data_requests[slot] = message.request
        await self.client.send_msgs([{"cmd": "Get", "keys": [key]}])

    async def preview_slot_data(self, message: p.PreviewSlotData) -> None:
        slot, request = message.slot, message.request
        error = self._slot_data_error(slot)
        if error:
            self.client.emit(p.SlotDataPreview(request, message=error))
            return
        values = self._slot_values(slot)
        if not values or not message.overrides.keys() <= values.keys():
            self.client.emit(
                p.SlotDataPreview(request, message="Override only fields published by this slot. Reload its slot data.")
            )
            return
        try:
            json.dumps(message.overrides, allow_nan=False)
        except (TypeError, ValueError, OverflowError, RecursionError):
            self.client.emit(p.SlotDataPreview(request, message="Override values must be valid JSON."))
            return
        team = self.client.team
        if team is None:
            return
        state = self.state
        info = self._roster()[slot]
        if slot == self.client.slot:
            received = [ReceivedItem(*item) for item in self.client.items_received]
            checked = frozenset(self.client.checked_locations)
            locations = frozenset(self.client.server_locations)
            entrances = {
                key: copy.deepcopy(self.client.stored_data[key])
                for key in self.client.connection.logic.entrance_keys
                if key in self.client.stored_data
            }
            progress = PreviewProgress(received, checked, locations, len(locations), entrances)
        else:
            remote = state.progress.get(slot)
            if remote is None:
                self.client.emit(
                    p.SlotDataPreview(request, message="Waiting for this player's WebHost progress. Try again after it loads.")
                )
                return
            progress = PreviewProgress(list(remote.received), remote.checked, None, (state.totals or {}).get(slot), {})
        try:
            data = copy.deepcopy({**values, **message.overrides})
            counts, note = await self.logic.preview_slot_data(info.name, info.game, data, slot, team, progress)
        except Exception as exc:  # noqa: BLE001 — third-party world code can fail independently of the live slot.
            counts, note = {}, f"Preview failed: {type(exc).__name__}: {exc}"
        if state is self.state and not self._slot_data_error(slot):
            self.client.emit(p.SlotDataPreview(request, counts, note))

    async def hint_next_best(self, slot_name: str) -> str | None:
        async with self._hint_lock:
            state = self.state
            if not self.client.connection.admin or not state.room or self.client.race_mode:
                return None
            slot = next((slot for slot, row in state.rows.items() if row["name"] == slot_name), None)
            if slot is None:
                return None
            if slot in state.failures:
                self.client.say(f"Can't rank hints for {slot_name}: its world didn't load.")
                return None
            progress, meta = state.progress.get(slot), state.metadata.get(slot)
            if progress is None or meta is None:
                # Reassigning a YAML drops its metadata until the next evaluation reloads it.
                self.client.say(f"{slot_name} is still loading; try again shortly.")
                return None
            pending = state.pending.setdefault(slot, set())
            open_items = {
                h["item"] for h in state.hints.get(slot, []) if h["receiving_player"] == slot and not h["found"]
            } | pending
            item_id = await self.logic.best_hint_item(
                slot_name, list(progress.received), set(meta["locations"] - progress.checked), open_items
            )
            if state is not self.state or not self.client.connection.admin or self._race_blocked():
                return None
            if item_id is None:
                self.client.say(f"No item would unlock new checks for {slot_name}.")
                return None
            pending.add(item_id)
            command = hint_command(slot_name, item_id)
            await self.client.send_msgs([{"cmd": "Say", "text": command}])
            return command

    async def assign(self, slot_name: str, yaml_name: str) -> None:
        state = self.state
        if yaml_name not in state.yaml_names:
            return
        await self.logic.assign(slot_name, yaml_name)
        if state is not self.state:
            return
        assignments = self.client.connection.assignments
        if slot_name == yaml_name:
            assignments.pop(slot_name, None)
        else:
            assignments[slot_name] = yaml_name
        self.client.persist_seed_data()
        self.client.say(f"Selected YAML {yaml_name} for {slot_name}. Reloading logic.")
        for slot, info in self._roster().items():
            if info.name == slot_name:
                state.metadata.pop(slot, None)
                state.failures.pop(slot, None)
                state.snapshots.pop(slot, None)
                if slot == self.client.slot:
                    await self.client.reload_logic()
        if state is self.state:
            await self._subscribe()
