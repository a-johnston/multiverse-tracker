"""Read-only progress monitor and explicit admin hint requests on the main connection."""

from __future__ import annotations

import asyncio
import shlex
from typing import TYPE_CHECKING, Any

from multiverse_tracker.session import protocol as p
from multiverse_tracker.webhost import Get, PlayerProgress, RoomRef, WebHostError, fetch_progress, fetch_totals, http_get

if TYPE_CHECKING:
    from multiverse_tracker.ap.logic import LogicService
    from multiverse_tracker.engine.snapshot import Snapshot
    from multiverse_tracker.session.client import SessionClient


def hint_command(player: str, item_id: int) -> str:
    return f"!admin /hint {shlex.quote(player)} {int(item_id)}"


class PlayersMonitor:
    def __init__(self, client: SessionClient, logic: LogicService, get: Get = http_get, interval: float = 65.0):
        self.client, self.logic, self.get, self.interval = client, logic, get, interval
        self.room: RoomRef | None = None
        self.progress: dict[int, PlayerProgress] = {}
        self.pending: dict[int, set[int]] = {}
        self.hints: dict[int, list[dict]] = {}
        self.rows: dict[int, dict] = {}
        self.metadata: dict[int, dict] = {}
        self.failures: dict[int, str] = {}
        self.snapshots: dict[int, Snapshot] = {}
        self.totals: dict[int, int] | None = None
        self.names: list[str] = []
        self._matches: set[str] | None = None
        self.status = ""
        self.dirty = False
        # The Players tab being closed turns all of this off: no tracker polling, no other-player logic.
        self.enabled = True
        self._failed = False
        self._task: asyncio.Task | None = None
        self._generation = 0
        self._hint_lock = asyncio.Lock()

    def start(self, room: RoomRef | None) -> None:
        self.stop()
        if not self.enabled:
            return
        self.room = room
        self.status = "Connect with a room URL to see other players." if room is None else "Loading tracker…"
        self._emit()
        self._task = self.client.spawn(self._run())

    def stop(self) -> None:
        self._generation += 1
        if self._task:
            self._task.cancel()
            self._task = None
        self.room = None
        self.progress.clear()
        self.pending.clear()
        self.hints.clear()
        self.rows.clear()
        self.metadata.clear()
        self.failures.clear()
        self.snapshots.clear()
        self.names = []
        self._matches = None
        self.totals = None
        self.dirty = False
        self._failed = False

    def logic_state(self, finder: int, location: int) -> str | None:
        """In-logic label for another player's hinted location, or None when that player's logic isn't known."""
        snap = self.snapshots.get(finder)
        if snap is None:
            return None
        if location in snap.in_logic_ids:
            return "In logic"
        return "Glitched" if location in snap.glitched_ids else "Not in logic"

    def _emit(self) -> None:
        self.client.emit(p.Players(list(self.rows.values()), self.status, list(self.names)))

    def _roster(self) -> dict[int, Any]:
        return {
            slot: info
            for slot, info in self.client.slot_info.items()
            if slot > 0 and info.type == 1 and (self.room is not None or slot == self.client.slot)
        }

    def _has_yaml(self, name: str) -> bool:
        return name in (self._matches or ()) or name in self.client.assignments

    async def _subscribe(self) -> None:
        generation = self._generation
        names, matches = await self.logic.yaml_catalog()
        if generation != self._generation:
            return
        self.names, self._matches = names, matches
        self.dirty = True
        self.client.runner.request_update()
        slots = [slot for slot, info in self._roster().items() if slot == self.client.slot or self._has_yaml(info.name)]
        keys = [
            key
            for slot in slots
            for key in (f"_read_hints_{self.client.team}_{slot}", f"_read_client_status_{self.client.team}_{slot}")
        ]
        if keys:
            self.client.set_notify(*keys)
        if slots:
            await self.client.send_msgs([{"cmd": "Get", "keys": [f"_read_slot_data_{slot}" for slot in slots]}])

    async def _run(self) -> None:
        await self._subscribe()
        while self.room:
            await self._poll()
            await asyncio.sleep(self.interval)

    async def _poll(self) -> None:
        room, generation = self.room, self._generation
        if room is None:
            return
        tracker = self.client._tracker
        try:
            totals = self.totals
            if totals is None:
                totals = await asyncio.to_thread(fetch_totals, room.base, tracker, self.get)
            progress = await asyncio.to_thread(fetch_progress, room.base, tracker, self.get)
        except WebHostError as error:
            if generation != self._generation:
                return
            self.status = f"Tracker unavailable ({error}); retrying."
            if not self._failed:
                self.client.emit(p.Printed([{"text": self.status}], "tracker"))
            self._failed = True
            self._emit()
            return
        if generation != self._generation:
            return
        self.totals, self.progress = totals, progress
        self.status, self._failed, self.dirty = "", False, True
        self._emit()
        self.client.runner.request_update()

    def on_hints(self, slot: int, hints: list[dict]) -> None:
        self.hints[slot] = hints
        seen = {hint["item"] for hint in hints if hint["receiving_player"] == slot}
        self.pending.setdefault(slot, set()).difference_update(seen)
        self.dirty = True

    def _race_blocked(self) -> bool:
        if not self.client.stored_data.get("_read_race_mode"):
            return False
        self.rows.clear()
        self.snapshots.clear()
        self.status = "Logic tracking is disabled during Race Mode."
        self._emit()
        return True

    def _row(self, slot: int, info: Any, state: str, options: str = "", *, snap: Snapshot | None = None) -> dict:
        progress = self.progress.get(slot)
        meta = self.metadata.get(slot, {})
        own = slot == self.client.slot
        checked = len(self.client.checked_locations) if own else len(progress.checked) if progress is not None else None
        total = len(self.client.server_locations) if own else (self.totals or {}).get(slot)
        in_logic = glitched = excluded = ignored = None
        if snap is not None:
            in_logic = snap.in_logic_count
            glitched = snap.glitched_count
            excluded = snap.excluded_count
            ignored = snap.ignored_count
            goal = self.client.stored_data.get(f"_read_client_status_{self.client.team}_{slot}") == 30
            state = "Goal" if goal else "BK" if (snap.stuck_count if own else in_logic) == 0 else "Going"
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
            "assigned": self.client.assignments.get(info.name, info.name),
            "can_hint": snap is not None and progress is not None,
        }

    def _fail(self, slot: int, info: Any, message: str) -> None:
        assigned = self.client.assignments.get(info.name, info.name)
        self.failures[slot] = message
        self.metadata.pop(slot, None)
        self.snapshots.pop(slot, None)
        self.rows[slot] = self._row(slot, info, "Error", message)
        self.client.emit(p.Problem("player_logic", f"{info.name} ({info.game}, YAML: {assigned}): {message}"))

    async def update(self) -> bool:
        """Refresh the live local row and, when dirty, evaluate other players from WebHost."""
        team = self.client.team
        if self._matches is None or not self.client._race_known or team is None:
            return False
        if self._race_blocked():
            return True
        dirty, self.dirty = self.dirty, False
        generation = self._generation
        previous = self.rows.copy()
        for slot, info in self._roster().items():
            own = slot == self.client.slot
            if not own and not dirty:
                continue
            name = info.name
            assigned = self.client.assignments.get(name, name)
            progress = self.progress.get(slot)
            key = f"_read_slot_data_{slot}"
            if not own and not self._has_yaml(name):
                self.rows[slot] = self._row(slot, info, "No YAML", "Right-click this row and choose Assign YAML.")
                continue
            if not own and (progress is None or key not in self.client.stored_data):
                self.rows[slot] = self._row(slot, info, "Waiting", "Waiting for tracker progress or slot data.")
                continue
            if own and not self.client._loaded:
                result = self.client.load_problem
                self.rows[slot] = (
                    self._row(slot, info, "Error", result.message)
                    if result and result.problem
                    else self._row(slot, info, "Waiting", "Loading your world.")
                )
                continue
            if own and self.client.evaluation_error:
                self.rows[slot] = self._row(slot, info, "Error", self.client.evaluation_error)
                continue
            if slot in self.failures:
                self.rows[slot] = self._row(slot, info, "Error", self.failures[slot])
                continue
            stage = "reading world details"
            try:
                if slot not in self.metadata:
                    if not own:
                        stage = "world setup"
                        result, _ = await self.logic.load(name, info.game, self.client.stored_data[key] or {}, None, slot, team)
                        if generation != self._generation or self._race_blocked():
                            return True
                        if result.problem is not None:
                            self._fail(slot, info, f"World setup failed: {result.message}")
                            continue
                    stage = "reading world details"
                    meta = await self.logic.player_metadata(name, assigned)
                    if generation != self._generation or self._race_blocked():
                        return True
                    self.metadata[slot] = meta
                if own:
                    waiting = "Waiting for live logic."
                    if self.client._snapshot is None and (keys := self.client.pending_entrance_keys()):
                        waiting = f"Waiting for entrance data: {', '.join(keys)}."
                    self.rows[slot] = self._row(slot, info, "Waiting", waiting, snap=self.client._snapshot)
                elif progress is not None:
                    stage = "logic evaluation"
                    hints = self.hints.get(slot, [])
                    hinted = {h["location"] for h in hints if h["finding_player"] == slot and not h["found"]}
                    snap = await self.logic.evaluate(
                        name,
                        list(progress.received),
                        set(self.metadata[slot]["locations"] - progress.checked),
                        set(),
                        [],
                        hinted,
                        [],
                        {},
                        count_excluded=False,
                    )
                    if generation != self._generation or self._race_blocked():
                        return True
                    self.snapshots[slot] = snap
                    self.rows[slot] = self._row(slot, info, "Waiting", snap=snap)
            except Exception as error:  # noqa: BLE001 — one broken apworld must not stop other players.
                if generation != self._generation:
                    return False
                self._fail(slot, info, f"{stage.capitalize()} failed: {type(error).__name__}: {error}")
        if dirty or self.rows != previous:
            self._emit()
        return dirty

    async def hint_next_best(self, slot_name: str) -> str | None:
        async with self._hint_lock:
            if not self.client.admin or not self.room or self.client.stored_data.get("_read_race_mode"):
                return None
            slot = next((slot for slot, row in self.rows.items() if row["name"] == slot_name), None)
            if slot is None:
                return None
            if slot in self.failures:
                self.client.emit(p.Printed([{"text": f"Can't rank hints for {slot_name}: its world didn't load."}], "tracker"))
                return None
            generation = self._generation
            progress, meta = self.progress.get(slot), self.metadata.get(slot)
            if progress is None or meta is None:
                # Reassigning a YAML drops its metadata until the next evaluation reloads it.
                self.client.emit(p.Printed([{"text": f"{slot_name} is still loading; try again shortly."}], "tracker"))
                return None
            pending = self.pending.setdefault(slot, set())
            open_items = {
                h["item"] for h in self.hints.get(slot, []) if h["receiving_player"] == slot and not h["found"]
            } | pending
            ranked = await self.logic.rank(
                slot_name, list(progress.received), set(meta["locations"] - progress.checked), open_items
            )
            if generation != self._generation or not self.client.admin or self._race_blocked():
                return None
            best = next((item for item in ranked if item.unlock > 0), None)
            if best is None:
                self.client.emit(p.Printed([{"text": f"No item would unlock new checks for {slot_name}."}], "tracker"))
                return None
            pending.add(best.item_id)
            command = hint_command(slot_name, best.item_id)
            await self.client.send_msgs([{"cmd": "Say", "text": command}])
            return command

    async def assign(self, slot_name: str, yaml_name: str) -> None:
        if yaml_name not in self.names:
            return
        generation = self._generation
        await self.logic.assign(slot_name, yaml_name)
        if generation != self._generation:
            return
        if slot_name == yaml_name:
            self.client.assignments.pop(slot_name, None)
        else:
            self.client.assignments[slot_name] = yaml_name
        self.client.persist_seed_data()
        self.client.emit(p.Printed([{"text": f"Selected YAML {yaml_name} for {slot_name}. Reloading logic."}], "tracker"))
        for slot, info in self._roster().items():
            if info.name == slot_name:
                self.metadata.pop(slot, None)
                self.failures.pop(slot, None)
                self.snapshots.pop(slot, None)
                if slot == self.client.slot:
                    await self.client.reload_logic()
        if generation == self._generation:
            await self._subscribe()
