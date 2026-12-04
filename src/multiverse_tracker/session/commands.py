"""Tracker commands. World code stays on the worker, never in command callbacks."""

from __future__ import annotations

from typing import TYPE_CHECKING

from CommonClient import ClientCommandProcessor
from MultiServer import mark_raw

from multiverse_tracker.engine.snapshot import ReceivedItem
from multiverse_tracker.session.protocol import Printed

if TYPE_CHECKING:
    from multiverse_tracker.session.client import SessionClient


class TrackerCommands(ClientCommandProcessor):
    ctx: SessionClient

    def __init__(self, ctx: SessionClient) -> None:
        super().__init__(ctx)

    def output(self, text: object) -> None:
        self.ctx.emit(Printed([{"text": str(text)}], "client"))

    def _run(self, operation: str, query: str = "", *, race_guard: bool = True) -> None:
        ctx, epoch = self.ctx, self.ctx._epoch
        if not ctx._loaded:
            self.output("Game not yet loaded. Check world/YAML diagnostics.")
            return
        if race_guard and (not ctx._race_known or ctx.stored_data.get("_read_race_mode")):
            self.output("Tracker commands are disabled during Race Mode.")
            return
        items = [ReceivedItem(*item) for item in ctx.items_received]
        name, manual = ctx._slot_name, tuple(ctx.manual)

        async def run() -> None:
            result = await ctx.logic.command(operation, name, query, items, manual)
            if epoch != ctx._epoch or (race_guard and ctx.stored_data.get("_read_race_mode")):
                return
            for parts in result or []:
                ctx.on_print_json({"data": parts, "type": "tracker"})

        ctx.spawn(run())

    @mark_raw
    def _cmd_inventory(self, filter_text: str = "") -> None:
        """List received items (optionally filtered)."""

        self._run("inventory", filter_text)

    @mark_raw
    def _cmd_prog_inventory(self, filter_text: str = "") -> None:
        """List progression items."""

        self._run("prog_inventory", filter_text)

    @mark_raw
    def _cmd_event_inventory(self, filter_text: str = "") -> None:
        """List collected event items."""
        self._run("event_inventory", filter_text)

    @mark_raw
    def _cmd_event_locations(self, filter_text: str = "") -> None:
        """List reached event locations."""
        self._run("event_locations", filter_text)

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
        self._run("explain", name)

    @mark_raw
    def _cmd_explain_more(self, name: str = "") -> None:
        """Expand an explanation supported by the world."""
        self._run("explain_more", name)

    @mark_raw
    def _cmd_get_logical_path(self, name: str = "") -> None:
        """Print the logical route to a location, entrance or region."""
        self._run("logical_path", name)

    def _cmd_debug_info(self) -> None:
        """Print world/version/checksum and generation errors, even when loading failed."""
        ctx = self.ctx
        name, loaded = ctx._slot_name, ctx._loaded
        selected_yaml = ctx.assignments.get(name, name)
        problem = ctx.load_problem

        self.output(f"Local Archipelago runtime: {ctx.archipelago_version}")
        if ctx.slot is not None:
            generator = ctx.generator_version.as_simple_string() if any(ctx.generator_version) else "unknown"
            self.output(
                f"Slot: {name} ({ctx.game}) · AP server: {ctx.server_version.as_simple_string()} · Seed generator: {generator}"
            )
            self.output(f"Remote checksum: {ctx.checksums.get(ctx.game)}")
            if ctx.stored_data.get("_read_race_mode"):
                self.output("Live logic: blocked by Race Mode.")
            elif not ctx._race_known:
                self.output("Live logic: waiting for Race Mode status.")
            elif ctx.evaluation_error:
                self.output(ctx.evaluation_error)
            elif loaded and (keys := ctx.pending_entrance_keys()):
                self.output(f"Live logic: waiting for entrance data: {', '.join(keys)}.")
            else:
                self.output("Live logic: snapshot available." if ctx._snapshot else "Live logic: no snapshot yet.")
        if problem and problem.message:
            self.output(problem.message)

        async def run() -> None:
            self.output(await ctx.logic.diagnostics(name, selected_yaml, loaded))

        ctx.spawn(run())
