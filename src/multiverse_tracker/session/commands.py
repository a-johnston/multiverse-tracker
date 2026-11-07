"""Tracker commands. World code stays on the worker, never in command callbacks."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from typing import TYPE_CHECKING

from CommonClient import ClientCommandProcessor
from MultiServer import mark_raw

from multiverse_tracker.engine import explain
from multiverse_tracker.engine.snapshot import ReceivedItem
from multiverse_tracker.session.protocol import Printed

if TYPE_CHECKING:
    from multiverse_tracker.engine.logic import LogicEngine
    from multiverse_tracker.session.client import SessionClient


class TrackerCommands(ClientCommandProcessor):
    ctx: SessionClient

    def __init__(self, ctx: SessionClient) -> None:
        super().__init__(ctx)

    def output(self, text: object) -> None:
        self.ctx.emit(Printed([{"text": str(text)}], "client"))

    def _run(
        self,
        operation: Callable[[LogicEngine, str, list[ReceivedItem]], explain.Messages],
        *,
        race_guard: bool = True,
    ) -> None:
        ctx, epoch = self.ctx, self.ctx._epoch
        if not ctx._loaded:
            self.output("Game not yet loaded. Check world/YAML diagnostics.")
            return
        if race_guard and (not ctx._race_known or ctx.stored_data.get("_read_race_mode")):
            self.output("Tracker commands are disabled during Race Mode.")
            return
        items = [ReceivedItem(*item) for item in ctx.items_received]
        name, manual = ctx._slot_name, tuple(ctx.manual)

        def work() -> explain.Messages:
            world = ctx.engine.world(name)
            extras = [
                ReceivedItem(world.item_name_to_id[n], -1, -1, 1)
                for n in manual
                if n in world.item_name_to_id and world.item_name_to_id[n] is not None
            ]
            return operation(ctx.engine, name, items + extras)

        async def run() -> None:
            result = await ctx.runner.run(work)
            if epoch != ctx._epoch or (race_guard and ctx.stored_data.get("_read_race_mode")):
                return
            for parts in result or []:
                ctx.on_print_json({"data": parts, "type": "tracker"})

        ctx.spawn(run())

    @mark_raw
    def _cmd_inventory(self, filter_text: str = "") -> None:
        """List received items (optionally filtered)."""

        def inventory(engine: LogicEngine, slot: str, items: list[ReceivedItem]) -> explain.Messages:
            world = engine.world(slot)
            counts = Counter(world.item_id_to_name[i.item] for i in items if i.item > 0)
            return explain.text("Inventory:") + [
                *explain.text("\n".join(f"{count}x: {name}" for name, count in sorted(counts.items()) if filter_text in name))
            ]

        self._run(inventory)

    @mark_raw
    def _cmd_prog_inventory(self, filter_text: str = "") -> None:
        """List progression items."""

        def inventory(engine: LogicEngine, slot: str, items: list[ReceivedItem]) -> explain.Messages:
            state = engine.collection_state(slot, items)
            world = engine.world(slot)
            return explain.text(
                "Progression Inventory:\n"
                + "\n".join(
                    f"{count}x: {name}" for name, count in sorted(state.prog_items[world.player].items()) if filter_text in name
                )
            )

        self._run(inventory)

    @mark_raw
    def _cmd_event_inventory(self, filter_text: str = "") -> None:
        """List collected event items."""
        self._events(filter_text, False)

    @mark_raw
    def _cmd_event_locations(self, filter_text: str = "") -> None:
        """List reached event locations."""
        self._events(filter_text, True)

    def _events(self, filter_text: str, locations: bool) -> None:
        def events(engine: LogicEngine, slot: str, items: list[ReceivedItem]) -> explain.Messages:
            world = engine.world(slot)
            state = engine.collection_state(slot, items)
            names = [
                loc.name if locations else loc.item.name
                for loc in state.advancements
                if loc.player == world.player and loc.item and not loc.address
            ]
            return explain.text("\n".join(name for name in sorted(names) if filter_text in name) or "No events")

        self._run(events)

    @mark_raw
    def _cmd_manually_collect(self, item_name: str = "") -> None:
        """Add a manual item without altering received items."""
        ctx = self.ctx
        if ctx.game is None:
            self.output("Game not yet loaded. Check world/YAML diagnostics.")
            return
        if item_name not in ctx.item_names[ctx.game].values():
            self.output(f"Unrecognized item {item_name}")
            return
        ctx.manual.append(item_name)
        ctx.persist_seed_data()
        ctx.runner.request_update()

    def _cmd_reset_manually_collect(self) -> None:
        """Clear manual items."""
        self.ctx.manual.clear()
        self.ctx.persist_seed_data()
        self.ctx.runner.request_update()

    @mark_raw
    def _cmd_ignore(self, location_name: str = "") -> None:
        """Hide a location from Checks."""
        self._ignore(location_name, True)

    @mark_raw
    def _cmd_unignore(self, location_name: str = "") -> None:
        """Restore a hidden location."""
        self._ignore(location_name, False)

    def _ignore(self, name: str, value: bool) -> None:
        ctx = self.ctx
        if ctx.game is None:
            self.output("Game not yet loaded. Check world/YAML diagnostics.")
            return
        ids = {label: code for code, label in ctx.location_names[ctx.game].items()}
        if name not in ids or ids[name] not in ctx.server_locations:
            self.output(f"Unrecognized location {name}")
            return
        if value:
            ctx.ignored.add(ids[name])
        else:
            ctx.ignored.discard(ids[name])
        ctx.persist_seed_data()
        ctx.runner.request_update()

    def _cmd_ignore_all(self) -> None:
        """Hide every currently in-logic location."""
        if self.ctx._snapshot:
            self.ctx.ignored.update(self.ctx._snapshot.in_logic_ids)
            self.ctx.persist_seed_data()
            self.ctx.runner.request_update()

    def _cmd_list_ignored(self) -> None:
        """List hidden locations."""
        self.output(
            "\n".join(self.ctx.location_names.lookup_in_game(i) for i in sorted(self.ctx.ignored)) or "No ignored locations"
        )

    def _cmd_reset_ignored(self) -> None:
        """Restore all hidden locations."""
        self.ctx.ignored.clear()
        self.ctx.persist_seed_data()
        self.ctx.runner.request_update()

    @mark_raw
    def _cmd_explain(self, name: str = "") -> None:
        """Explain a location or region rule."""
        self._run(lambda e, s, i: explain.explain(e, s, name, i))

    @mark_raw
    def _cmd_explain_more(self, name: str = "") -> None:
        """Expand an explanation supported by the world."""
        self._run(lambda e, s, i: explain.explain_more(e, s, name, i))

    @mark_raw
    def _cmd_get_logical_path(self, name: str = "") -> None:
        """Print the logical route to a location, entrance or region."""
        self._run(lambda e, s, i: explain.logical_path(e, s, name, i))

    def _cmd_debug_info(self) -> None:
        """Print world/version/checksum and generation errors, even when loading failed."""
        ctx = self.ctx
        name, loaded = ctx._slot_name, ctx._loaded
        problem = ctx.load_problem

        def debug() -> str:
            import worlds

            lines = [
                f"Known slots: {ctx.engine.slot_names()}",
                f"YAML errors: {getattr(ctx.engine, '_yaml_problems', [])}",
                f"Failed worlds: {list(worlds.failed_world_loads)}",
            ]
            if loaded:
                world = ctx.engine.world(name)
                lines += [
                    f"Local world: {world.game}, version {world.world_version}",
                    f"Local checksum: {world.get_data_package_data()['checksum']}",
                ]
            return "\n".join(lines)

        self.output(f"Remote checksum: {ctx.checksums.get(ctx.game)}")
        if problem and problem.message:
            self.output(problem.message)

        async def run() -> None:
            self.output(await ctx.runner.run(debug))

        ctx.spawn(run())
