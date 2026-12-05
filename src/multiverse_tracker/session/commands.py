"""Tracker commands. World code stays on the worker, never in command callbacks."""

from __future__ import annotations

from typing import TYPE_CHECKING

from CommonClient import ClientCommandProcessor
from MultiServer import mark_raw

from multiverse_tracker.engine import explain
from multiverse_tracker.engine.snapshot import ReceivedItem

if TYPE_CHECKING:
    from multiverse_tracker.engine.explain import Report
    from multiverse_tracker.session.client import SessionClient

NOT_LOADED = "Game not yet loaded. Check world/YAML diagnostics."


class TrackerCommands(ClientCommandProcessor):
    ctx: SessionClient

    def output(self, text: object) -> None:
        self.ctx.say(str(text), "client")

    def _run(self, report: Report, query: str = "") -> None:
        ctx = self.ctx
        connection, logic = ctx.connection, ctx.connection.logic
        if not logic.loaded:
            self.output(NOT_LOADED)
            return
        if not connection.race_known or ctx.race_mode:
            self.output("Tracker commands are disabled during Race Mode.")
            return
        items = [ReceivedItem(*item) for item in ctx.items_received]
        name, manual = connection.slot_name, tuple(connection.manual)

        async def run() -> None:
            result = await ctx.logic.report(report, name, query, items, manual)
            if logic is not ctx.connection.logic or ctx.race_mode:
                return
            for parts in result:
                ctx.on_print_json({"data": parts, "type": "tracker"})

        ctx.spawn(run())

    @mark_raw
    def _cmd_inventory(self, filter_text: str = "") -> None:
        """List received items (optionally filtered)."""
        self._run(explain.inventory, filter_text)

    @mark_raw
    def _cmd_prog_inventory(self, filter_text: str = "") -> None:
        """List progression items."""
        self._run(explain.prog_inventory, filter_text)

    @mark_raw
    def _cmd_event_inventory(self, filter_text: str = "") -> None:
        """List collected event items."""
        self._run(explain.event_inventory, filter_text)

    @mark_raw
    def _cmd_event_locations(self, filter_text: str = "") -> None:
        """List reached event locations."""
        self._run(explain.event_locations, filter_text)

    @mark_raw
    def _cmd_manually_collect(self, item_name: str = "") -> None:
        """Add a manual item without altering received items."""
        ctx = self.ctx
        if not ctx.game:
            self.output(NOT_LOADED)
            return
        if item_name not in ctx.item_names[ctx.game].values():
            self.output(f"Unrecognized item {item_name}")
            return
        ctx.connection.manual.append(item_name)
        ctx.persist_seed_data()
        ctx.runner.request_update()

    def _cmd_reset_manually_collect(self) -> None:
        """Clear manual items."""
        self.ctx.connection.manual.clear()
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
        if not ctx.game:
            self.output(NOT_LOADED)
            return
        ids = {label: code for code, label in ctx.location_names[ctx.game].items()}
        if name not in ids or ids[name] not in ctx.server_locations:
            self.output(f"Unrecognized location {name}")
            return
        if value:
            ctx.connection.ignored.add(ids[name])
        else:
            ctx.connection.ignored.discard(ids[name])
        ctx.persist_seed_data()
        ctx.runner.request_update()

    def _cmd_ignore_all(self) -> None:
        """Hide every currently in-logic location."""
        if snapshot := self.ctx.connection.logic.snapshot:
            self.ctx.connection.ignored.update(snapshot.in_logic_ids)
            self.ctx.persist_seed_data()
            self.ctx.runner.request_update()

    def _cmd_list_ignored(self) -> None:
        """List hidden locations."""
        ignored = sorted(self.ctx.connection.ignored)  # Empty while disconnected, when no game is set.
        self.output("\n".join(self.ctx.location_names.lookup_in_game(i) for i in ignored) or "No ignored locations")

    def _cmd_reset_ignored(self) -> None:
        """Restore all hidden locations."""
        self.ctx.connection.ignored.clear()
        self.ctx.persist_seed_data()
        self.ctx.runner.request_update()

    @mark_raw
    def _cmd_explain(self, name: str = "") -> None:
        """Explain a location or region rule."""
        self._run(explain.explain, name)

    @mark_raw
    def _cmd_explain_more(self, name: str = "") -> None:
        """Expand an explanation supported by the world."""
        self._run(explain.explain_more, name)

    @mark_raw
    def _cmd_get_logical_path(self, name: str = "") -> None:
        """Print the logical route to a location, entrance or region."""
        self._run(explain.logical_path, name)

    def _cmd_debug_info(self) -> None:
        """Print world/version/checksum and generation errors, even when loading failed."""
        ctx = self.ctx
        connection, logic = ctx.connection, ctx.connection.logic
        name, loaded = connection.slot_name, logic.loaded
        selected_yaml = connection.assignments.get(name, name)

        self.output(f"Local Archipelago runtime: {ctx.archipelago_version}")
        if ctx.slot is not None:
            generator = ctx.generator_version.as_simple_string() if any(ctx.generator_version) else "unknown"
            self.output(
                f"Slot: {name} ({ctx.game}) · AP server: {ctx.server_version.as_simple_string()} · Seed generator: {generator}"
            )
            self.output(f"Remote checksum: {ctx.checksums.get(ctx.game)}")
            if ctx.race_mode:
                self.output("Live logic: blocked by Race Mode.")
            elif not connection.race_known:
                self.output("Live logic: waiting for Race Mode status.")
            elif logic.evaluation_error:
                self.output(logic.evaluation_error)
            elif loaded and (keys := ctx.pending_entrance_keys()):
                self.output(f"Live logic: waiting for entrance data: {', '.join(keys)}.")
            else:
                self.output("Live logic: snapshot available." if logic.snapshot else "Live logic: no snapshot yet.")
        if logic.problem and logic.problem.message:
            self.output(logic.problem.message)

        async def run() -> None:
            self.output(await ctx.logic.diagnostics(name, selected_yaml, loaded))

        ctx.spawn(run())
