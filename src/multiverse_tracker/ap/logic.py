"""Worker-backed desktop logic facade. No AP objects leave this interface."""

from __future__ import annotations

import copy
from collections.abc import Collection
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from multiverse_tracker.engine.snapshot import ReceivedItem, Snapshot

if TYPE_CHECKING:
    from multiverse_tracker.engine.explain import Messages, Report
    from multiverse_tracker.engine.logic import LogicEngine
    from multiverse_tracker.session.runner import LogicRunner

_UNSET = object()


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

    async def best_hint_item(self, name: str, items: list[ReceivedItem], missing: set[int], open_items: set[int]) -> int | None:
        from multiverse_tracker.engine.ranking import best_hint_item

        return await self._runner.run(best_hint_item, self._engine, name, items, missing, open_items)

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
            note = "Some worlds may ignore these overrides."
            if progress.locations is None:
                note += " WebHost doesn't provide the full set of check IDs for this slot."
            return {"in_logic": snap.in_logic_count, "glitched": snap.glitched_count, "excluded": snap.excluded_count}, note

        return await self._runner.run(work)

    async def evaluate(
        self,
        name: str,
        items: list[ReceivedItem],
        missing: set[int],
        *,
        ignored: Collection[int] = (),
        manual: Collection[str] = (),
        hinted: Collection[int] = (),
        entrances: Collection[tuple[str, Any]] = (),
        applied: dict[str, Any] | None = None,
    ) -> Snapshot:
        """Evaluate a loaded slot. `applied` remembers which entrance values its world has already seen."""

        def work() -> Snapshot:
            for key, value in entrances:
                if applied is None or applied.get(key, _UNSET) != value:
                    original = copy.deepcopy(value)
                    self._engine.apply_found_entrances(name, key, value)
                    if applied is not None:
                        applied[key] = original
            return self._engine.evaluate(name, items, missing, ignored, manual, hinted)

        return await self._runner.run(work)

    async def report(self, report: Report, name: str, query: str, items: list[ReceivedItem], manual: Collection[str]) -> Messages:
        """Run a console report, counting manually collected items as received."""

        def work() -> Messages:
            ids = self._engine.world(name).item_name_to_id
            extras = [ReceivedItem(ids[n], -1, -1, 1) for n in manual if ids.get(n) is not None]
            return report(self._engine, name, query, items + extras)

        return await self._runner.run(work)

    async def diagnostics(self, name: str, selected_yaml: str, loaded: bool) -> str:
        def work():
            import worlds

            path = self._engine.yaml_path(selected_yaml)
            lines = [
                f"Players folder: {self._engine.players_dir.absolute()}",
                f"Selected YAML: {path or f'no usable file for {selected_yaml!r}'}",
                f"YAML choices: {self._engine.yaml_names()}",
                f"YAML errors: {self._engine.yaml_problems}",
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
