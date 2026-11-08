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
        if room is None:
            self.status = "Connect with a room URL to see other players."
            self._emit()
        else:
            self.status = "Loading tracker…"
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

    def matched(self) -> dict[int, Any]:
        return {
            slot: info
            for slot, info in self.client.slot_info.items()
            if info.type == 1 and (info.name in self.names or info.name in self.client.assignments)
        }

    async def _subscribe(self) -> None:
        generation = self._generation
        names = await self.logic.yaml_names()
        if generation != self._generation:
            return
        self.names = names
        slots = self.matched()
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

    def _failed_row(self, slot: int, info: Any, progress: PlayerProgress, assigned: str, message: str) -> dict:
        return {
            "slot": slot,
            "name": info.name,
            "game": info.game,
            "yaml": "",
            "options": f"Couldn't load this world: {message}",
            "in_logic": None,
            "glitched": None,
            "checked": len(progress.checked),
            "total": (self.totals or {}).get(slot, 0),
            "last_check": progress.last_check.timestamp() if progress.last_check else None,
            "state": "Error",
            "assigned": assigned,
        }

    async def update(self) -> bool:
        """Evaluate dirty players. Returns True when per-player logic changed, so hints can be relabeled."""
        if not self.room or not self.dirty or not self.client._race_known or self.client.team is None:
            return False
        if self._race_blocked():
            return True
        self.dirty = False
        generation = self._generation
        for slot, info in self.matched().items():
            progress = self.progress.get(slot)
            key = f"_read_slot_data_{slot}"
            if progress is None or key not in self.client.stored_data:
                continue
            name = info.name
            assigned = self.client.assignments.get(name, name)
            if slot in self.failures:
                # A failed load is not retried every poll; assigning another YAML or reconnecting retries it.
                self.rows[slot] = self._failed_row(slot, info, progress, assigned, self.failures[slot])
                continue
            try:
                if slot not in self.metadata:
                    if slot == self.client.slot:
                        own = self.client.load_problem
                        if own is not None and own.problem is not None:
                            self.failures[slot] = own.message
                            self.rows[slot] = self._failed_row(slot, info, progress, assigned, own.message)
                            continue
                        if not self.client._loaded:
                            continue
                    else:
                        result, _ = await self.logic.load(
                            name, info.game, self.client.stored_data[key] or {}, None, slot, self.client.team
                        )
                        if generation != self._generation:
                            return False
                        if result.problem is not None:
                            self.failures[slot] = result.message
                            self.rows[slot] = self._failed_row(slot, info, progress, assigned, result.message)
                            self.snapshots.pop(slot, None)
                            continue
                    metadata = await self.logic.player_metadata(name, assigned)
                    if generation != self._generation or self._race_blocked():
                        return True
                    self.metadata[slot] = metadata
                meta = self.metadata[slot]
                hints = self.hints.get(slot, [])
                hinted = {h["location"] for h in hints if h["finding_player"] == slot and not h["found"]}
                snap = await self.logic.evaluate(
                    name,
                    list(progress.received),
                    set(meta["locations"] - progress.checked),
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
                in_logic = sum(entry.group in {"default", "hinted"} for entry in snap.entries)
                glitched = sum(entry.group in {"glitched", "hinted_glitched"} for entry in snap.entries)
                goal = self.client.stored_data.get(f"_read_client_status_{self.client.team}_{slot}") == 30
                self.rows[slot] = {
                    "slot": slot,
                    "name": name,
                    "game": info.game,
                    "yaml": meta["yaml"],
                    "options": meta["options"],
                    "in_logic": in_logic,
                    "glitched": glitched,
                    "checked": len(progress.checked),
                    "total": (self.totals or {}).get(slot, len(meta["locations"])),
                    "last_check": progress.last_check.timestamp() if progress.last_check else None,
                    "state": "Goal" if goal else "BK" if in_logic == 0 else "Going",
                    "assigned": assigned,
                }
            except Exception as error:  # noqa: BLE001 — one broken apworld must not stop other players.
                if generation != self._generation:
                    return False
                message = f"{type(error).__name__}: {error}"
                self.failures[slot] = message
                self.metadata.pop(slot, None)
                self.snapshots.pop(slot, None)
                self.rows[slot] = self._failed_row(slot, info, progress, assigned, message)
        self._emit()
        return True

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
        for slot, info in self.matched().items():
            if info.name == slot_name:
                self.metadata.pop(slot, None)
                self.failures.pop(slot, None)
                self.snapshots.pop(slot, None)
                if slot == self.client.slot:
                    await self.client.reload_logic()
        await self._subscribe()
        self.dirty = True
        self.client.runner.request_update()
