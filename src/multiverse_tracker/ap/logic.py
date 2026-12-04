"""Worker-backed desktop logic facade. No AP objects leave this interface."""

from __future__ import annotations

import copy
from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from multiverse_tracker.engine import explain
from multiverse_tracker.engine.snapshot import ReceivedItem

if TYPE_CHECKING:
    from multiverse_tracker.engine.logic import LogicEngine
    from multiverse_tracker.session.runner import LogicRunner


@dataclass(frozen=True, slots=True)
class PreviewProgress:
    items: list[ReceivedItem]
    checked: frozenset[int]
    locations: frozenset[int] | None
    total: int | None
    entrances: dict[str, Any]


def _entrance_keys(engine: LogicEngine, name: str, number: int, team: int) -> tuple[str, ...]:
    world = engine.world(name)
    if not callable(getattr(world, "reconnect_found_entrances", None)):
        return ()
    raw = getattr(world, "found_entrances_datastorage_key", ()) or ()
    keys = (raw,) if isinstance(raw, str) else tuple(raw)
    return tuple(key.format(player=number, team=team) for key in keys)


class LogicService:
    def __init__(self, engine: LogicEngine, runner: LogicRunner) -> None:
        self._engine, self._runner = engine, runner

    async def yaml_catalog(self) -> tuple[list[str], set[str]]:
        return await self._runner.run(self._engine.yaml_catalog)

    async def player_metadata(self, name: str, assigned: str) -> dict:
        def work():
            path = self._engine.yaml_path(assigned)
            locations = self._engine.location_ids(name)
            try:
                options = self._engine.options_summary(name)
            except Exception as error:  # noqa: BLE001 — display-only metadata must not discard valid logic counts.
                options = f"Options summary unavailable: {type(error).__name__}: {error}"
            return {"yaml": str(path) if path else "", "options": options, "locations": locations}

        return await self._runner.run(work)

    async def assign(self, name: str, yaml_name: str) -> None:
        await self._runner.run(self._engine.assign, name, yaml_name)

    async def restore_assignments(self, assignments: dict[str, str]) -> dict[str, str]:
        return await self._runner.run(self._engine.restore_assignments, assignments)

    async def rank(self, name: str, items: list[ReceivedItem], missing: set[int], open_items: set[int]):
        from multiverse_tracker.engine.ranking import rank

        return await self._runner.run(rank, self._engine, name, items, missing, open_items)

    async def load(self, name: str, game: str, data: dict, locations: set[int] | None, number: int, team: int):
        def work():
            result = self._engine.load_slot(name, game, data, locations, slot_number=number)
            return result, _entrance_keys(self._engine, name, number, team) if result.problem is None else ()

        return await self._runner.run(work)

    async def preview_slot_data(
        self, name: str, game: str, data: dict, number: int, team: int, progress: PreviewProgress
    ) -> tuple[dict[str, int], str]:
        def work() -> tuple[dict[str, int], str]:
            scratch = self._engine.fork()
            result = scratch.load_slot(name, game, data, progress.locations, slot_number=number)
            if result.problem is not None:
                return {}, result.message
            if not result.used_slot_data:
                return {}, "This world didn't use slot data to reconstruct its logic. Its YAML alone determined the result."
            locations = scratch.location_ids(name)
            if result.location_mismatch or not progress.checked <= locations:
                return {}, "The simulated check IDs don't match the room's known checks. Try fewer overrides."
            if progress.total is not None and len(locations) != progress.total:
                return {}, f"Generated {len(locations)} checks, but the room has {progress.total}. Try fewer overrides."
            for key in _entrance_keys(scratch, name, number, team):
                if key not in progress.entrances:
                    return {}, "This world needs entrance data that is not available for this preview."
                scratch.apply_found_entrances(name, key, progress.entrances[key])
            snap = scratch.evaluate(name, progress.items, locations - progress.checked)
            note = "Unvalidated: worlds can ignore individual slot-data values."
            if progress.locations is None:
                note += " WebHost doesn't provide the full set of check IDs for this slot."
            return {"in_logic": snap.in_logic_count, "glitched": snap.glitched_count, "excluded": snap.excluded_count}, note

        return await self._runner.run(work)

    async def evaluate(
        self,
        name: str,
        items: list[ReceivedItem],
        missing: set[int],
        ignored: set[int],
        manual: list[str],
        hinted: set[int],
        entrances: list[tuple[str, Any]],
        applied: dict[str, Any],
        *,
        count_excluded: bool = False,
    ):
        def work():
            for key, value in entrances:
                if key not in applied or applied[key] != value:
                    original = copy.deepcopy(value)
                    self._engine.apply_found_entrances(name, key, value)
                    applied[key] = original
            if count_excluded:
                return self._engine.evaluate(name, items, missing, ignored, manual, hinted, count_excluded=True)
            return self._engine.evaluate(name, items, missing, ignored, manual, hinted)

        return await self._runner.run(work)

    async def command(self, operation: str, name: str, query: str, items: list[ReceivedItem], manual: tuple[str, ...]):
        def work():
            engine = self._engine
            world = engine.world(name)
            extras = [
                ReceivedItem(world.item_name_to_id[n], -1, -1, 1)
                for n in manual
                if n in world.item_name_to_id and world.item_name_to_id[n] is not None
            ]
            inventory = items + extras
            if operation in {"explain", "explain_more", "logical_path"}:
                return getattr(explain, operation)(engine, name, query, inventory)
            if operation == "inventory":
                counts = Counter(world.item_id_to_name[i.item] for i in inventory if i.item > 0)
                return explain.text("Inventory:") + explain.text(
                    "\n".join(f"{count}x: {label}" for label, count in sorted(counts.items()) if query in label)
                )
            state = engine.collection_state(name, inventory)
            if operation == "prog_inventory":
                return explain.text(
                    "Progression Inventory:\n"
                    + "\n".join(
                        f"{count}x: {label}" for label, count in sorted(state.prog_items[world.player].items()) if query in label
                    )
                )
            if operation in {"event_inventory", "event_locations"}:
                names = [
                    loc.name if operation == "event_locations" else loc.item.name
                    for loc in state.advancements
                    if loc.player == world.player and loc.item and not loc.address
                ]
                return explain.text("\n".join(label for label in sorted(names) if query in label) or "No events")
            raise ValueError("Unknown logic operation")

        return await self._runner.run(work)

    async def diagnostics(self, name: str, selected_yaml: str, loaded: bool) -> str:
        def work():
            import worlds

            path = self._engine.yaml_path(selected_yaml)
            lines = [
                f"Players folder: {self._engine._players_dir.absolute()}",
                f"Selected YAML: {path or f'no usable file for {selected_yaml!r}'}",
                f"YAML choices: {self._engine.yaml_names()}",
                f"YAML errors: {self._engine._yaml_problems}",
                f"Failed worlds: {list(worlds.failed_world_loads)}",
                "Reconstruction: unvalidated; matching location IDs do not verify access rules.",
            ]
            if loaded:
                world = self._engine.world(name)
                lines.append(f"Local world: {world.game}, version {world.world_version.as_simple_string()}")
                try:
                    lines.append(f"Local checksum: {world.get_data_package_data()['checksum']}")
                except Exception as error:  # noqa: BLE001 — a world can load even if its data package cannot be inspected.
                    lines.append(f"Local checksum unavailable: {type(error).__name__}: {error}")
            return "\n".join(lines)

        return await self._runner.run(work)
