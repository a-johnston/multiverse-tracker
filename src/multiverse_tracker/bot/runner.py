"""UI-driven hint-pass coordinator. No AP objects, networking internals or timers.

BotRuntime is the extension point; policy and durable accounting remain here.
A pass is a bounded operation, never an automatically resumed background job.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path

from multiverse_tracker.address import normalize
from multiverse_tracker.ap.runtime import BotRuntime, RuntimeConfig, RuntimeFactory, SlotObservation, stock_runtime
from multiverse_tracker.bot.policy import HintPass, SlotRecord, blocked
from multiverse_tracker.bot.store import BotStateStore, StateError
from multiverse_tracker.paths import data_dir
from multiverse_tracker.session import protocol as p


class BotRunner:
    def __init__(
        self,
        address: str,
        password: str,
        players_dir: Path | str,
        admin_slot: str | None = None,
        store_dir: Path | None = None,
        on_event: Callable[[p.Message], None] = lambda event: None,
        *,
        room_password: str = "",
        runtime_factory: RuntimeFactory = stock_runtime,
    ) -> None:
        if not password:
            raise ValueError("An admin password is required.")
        self.config = RuntimeConfig(normalize(address), password, Path(players_dir), admin_slot, room_password)
        self.store_dir = Path(store_dir) if store_dir is not None else data_dir() / "bot"
        self.on_event = on_event
        self.runtime: BotRuntime = runtime_factory(self.config, self.changed, self.output)
        self.store: BotStateStore | None = None
        self.seed: str | None = None
        self.records: dict[tuple[int, int], SlotRecord] = {}
        self.running = False
        self.failed = False
        self.closing = False
        self._refresh_task: asyncio.Task | None = None
        self._start_task: asyncio.Task | None = None
        self._pass_task: asyncio.Task | None = None
        self._stop_task: asyncio.Task | None = None
        self._cancel = False
        self._last_pass = p.BotPassStatus(False, 0, 0, 0, 0, 0, "No pass run")

    def emit(self, event: p.Message) -> None:
        def clean(value):
            if isinstance(value, str):
                for secret in (self.config.password, self.config.room_password):
                    if secret:
                        value = value.replace(secret, "[redacted]")
                return value
            if isinstance(value, list):
                return [clean(v) for v in value]
            if isinstance(value, dict):
                return {k: clean(v) for k, v in value.items()}
            return value

        self.on_event(type(event)(**clean(asdict(event))))

    def output(self, kind: str, text: str) -> None:
        self.emit(p.BotAdminOutput(text) if kind == "admin" else p.BotLog(text))

    def fail(self, error: BaseException | str) -> None:
        if self.failed:
            return
        self.failed = True
        self._cancel = True
        self.output("log", f"Bot disabled: {error}")
        self.emit(p.BotStatus(False, "Bot disabled; see log."))
        # Run cleanup outside the refresh/pass task that discovered the error.
        if self._stop_task is None:
            self._stop_task = asyncio.create_task(self._shutdown())

    async def start(self) -> None:
        self._start_task = asyncio.current_task()
        try:
            await self.runtime.start()
            self.running = True
            self.emit(p.BotStatus(True, "Bot running"))
            self.changed()
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001 — startup errors must be redacted and contained.
            self.fail(error)
        finally:
            self._start_task = None

    def changed(self) -> None:
        if self.closing or self.failed:
            return
        if self._refresh_task is None or self._refresh_task.done():
            self._refresh_task = asyncio.create_task(self._refresh())

    async def _refresh(self) -> None:
        try:
            views = self.runtime.observations()
            for view in views:
                if not view.seed:
                    continue
                if self.seed is not None and self.seed != view.seed:
                    raise StateError("Room seed changed; stop and restart the bot.")
                if self.store is None:
                    self.seed = view.seed
                    self.store = BotStateStore(self.store_dir, view.seed)
                    self.store.acquire()
                key = (view.team, view.number)
                if key not in self.records:
                    self.records[key] = self.store.load(*key)
                record = self.records[key]
                # Don't reconcile an in-flight request while its own delivery
                # coroutine is accounting for the same hint.
                if not self.pass_running and view.ready and record.pending_item is not None and self._new_hint(view, record):
                    record.hints_used += 1
                    record.pending_item, record.pending_seen = None, []
                    self._save(view, record)
                    self.output("log", f"{view.name}: interrupted hint confirmed; pass was not resumed.")
            self.emit(p.BotSlots(self.rows()))
        except Exception as error:  # noqa: BLE001 — corrupt history or changed seed disables delivery.
            self.fail(error)

    @property
    def pass_running(self) -> bool:
        return self._pass_task is not None and not self._pass_task.done()

    def _record(self, view: SlotObservation) -> SlotRecord | None:
        return self.records.get((view.team, view.number))

    def _save(self, view: SlotObservation, record: SlotRecord) -> None:
        if self.store is None:
            raise StateError("Hint history isn't ready.")
        self.store.save(view.team, view.number, record)

    @staticmethod
    def _new_hint(view: SlotObservation, record: SlotRecord) -> bool:
        return any(
            h.item == record.pending_item and h.receiver in view.receivers and [h.finder, h.location] not in record.pending_seen
            for h in view.hints
        )

    def rows(self) -> list[dict]:
        rows = []
        for view in self.runtime.observations():
            record = self._record(view)
            rows.append(
                {
                    "name": view.name,
                    "count": view.count,
                    "connected": view.connected,
                    "state": "Uncertain delivery"
                    if record and record.pending_item is not None
                    else (view.problem or ("Ready" if view.ready else "Waiting for state")),
                    "hints_used": record.hints_used if record else 0,
                    "reserved": record.reserved if record else 0,
                    "opted_out": record.opted_out if record else False,
                    "reconstruction": view.reconstruction + (" (validated)" if view.verified else " (unvalidated)"),
                    "goal": view.goal,
                    "go_mode": view.beaten,
                }
            )
        return rows

    async def set_opted_out(self, name: str, value: bool) -> None:
        await self._refresh()
        view = next((v for v in self.runtime.observations() if v.name == name), None)
        if view is None or (record := self._record(view)) is None:
            self.output("log", "Wait for the slot's seed identity before changing exclusions.")
            return
        record.opted_out = value
        try:
            self._save(view, record)
        except Exception as error:  # noqa: BLE001 — never silently lose a host exclusion.
            self.fail(error)
        self.changed()

    async def acknowledge_pending(self, name: str) -> None:
        if self.pass_running:
            self.output("log", "Finish or cancel the active pass first.")
            return
        await self._refresh()
        view = next((v for v in self.runtime.observations() if v.name == name), None)
        if view is None or (record := self._record(view)) is None or record.pending_item is None:
            return
        record.pending_item, record.pending_seen = None, []
        try:
            self._save(view, record)  # Never refund an ambiguous network effect.
        except Exception as error:  # noqa: BLE001 — history must be durable before acknowledging.
            self.fail(error)
            return
        self.output("log", f"{name}: uncertainty acknowledged; reserved allowance retained. No hint resent.")
        self.changed()

    def cancel_pass(self) -> None:
        self._cancel = True
        if self.pass_running:
            self.output("log", "Cancelling: unsent hints will be skipped; waiting for the active request to settle.")

    async def run_pass(self, request: HintPass) -> None:
        if not self.running or self.failed or self.closing:
            self.output("log", "Start the bot before running a hint pass.")
            return
        if self.pass_running:
            self.output("log", "A hint pass is already running.")
            return
        self._pass_task = asyncio.current_task()
        self._cancel = False
        total = completed = confirmed = skipped = uncertain = 0

        def progress(message: str, running: bool = True) -> None:
            self._last_pass = p.BotPassStatus(running, completed, total, confirmed, skipped, uncertain, message)
            self.emit(self._last_pass)
            self.emit(p.BotSlots(self.rows()))

        try:
            await self._refresh()
            if self.failed:
                return
            known = {v.name: v for v in self.runtime.observations()}
            names = (
                list(request.slots)
                if request.slots
                else [n for n, v in known.items() if (record := self._record(v)) is not None and not record.opted_out]
            )
            if any(name not in known for name in names):
                raise ValueError("A selected recipient is no longer in the room.")
            total = len(names) * request.hints_per_player
            progress("Running hint pass")
            # Round-robin: everybody gets their first hint before anybody gets
            # a second. Options and recipient scope are fixed for this pass.
            for _round in range(request.hints_per_player):
                for name in names:
                    if self._cancel or self.failed:
                        break
                    views = {v.name: v for v in self.runtime.observations()}
                    view = views[name]
                    record = self._record(view)
                    reason = (
                        "Race mode"
                        if any(v.race for v in views.values())
                        else (blocked(view, record, request) if record else "Hint history not ready")
                    )
                    if reason:
                        completed += 1
                        skipped += 1
                        self.output("log", f"{name}: skipped — {reason}")
                        progress("Running hint pass")
                        continue
                    assert record is not None
                    try:
                        candidates = await self.runtime.candidates(name, view.revision)
                    except Exception as error:  # noqa: BLE001 — isolate arbitrary world recommendation failures.
                        self.output("log", f"{name}: recommendation failed: {error}")
                        candidates = []
                    current = next(v for v in self.runtime.observations() if v.name == name)
                    # Revalidate policy as well as the runtime's revision guard.
                    reason = blocked(current, record, request)
                    if self._cancel:
                        break
                    if not candidates or current.revision != view.revision or reason:
                        completed += 1
                        skipped += 1
                        self.output("log", f"{name}: skipped — {reason or 'no current candidate; run a fresh pass'}")
                        progress("Running hint pass")
                        continue
                    candidate = candidates[0]
                    record.reserved += 1
                    record.pending_item = candidate.item
                    record.pending_seen = [[h.finder, h.location] for h in current.hints if h.item == candidate.item]
                    self._save(current, record)  # durable intent BEFORE the network side effect
                    result = await self.runtime.request_hint(
                        name,
                        candidate.item,
                        current.revision,
                        allowed=lambda record=record: not self._cancel and not self.failed and not record.opted_out,
                    )
                    if result.outcome == "confirmed":
                        record.hints_used += 1
                        record.pending_item, record.pending_seen = None, []
                        confirmed += 1
                        self.output("log", f"{name}: hint confirmed — {candidate.name} (unlocks {candidate.unlocks})")
                    elif result.outcome == "rejected":
                        # Runtime guarantees rejection occurred before sending.
                        record.reserved -= 1
                        record.pending_item, record.pending_seen = None, []
                        skipped += 1
                        self.output("log", f"{name}: skipped — {result.message}")
                    else:
                        uncertain += 1
                        self.output("log", f"{name}: uncertain delivery; allowance retained, no retry.")
                    self._save(current, record)
                    completed += 1
                    progress("Running hint pass")
                if self._cancel or self.failed:
                    break
        except asyncio.CancelledError:
            # Closing/crashing after a send leaves durable intent; never resume.
            self._cancel = True
            raise
        except (StateError, OSError) as error:
            self.fail(error)
        except Exception as error:  # noqa: BLE001 — ambiguous delivery must stop the pass without retrying.
            # This also contains authentication failures. Preserve intent and
            # stop rather than retrying with another item/player.
            self.fail(error)
        finally:
            progress("Pass cancelled" if self._cancel else "Pass complete", False)
            self._pass_task = None
            self.changed()

    async def admin(self, command: str) -> None:
        if self.failed or not self.running:
            self.output("admin", "Bot isn't running.")
            return
        try:
            await self.runtime.admin(command)
        except Exception as error:  # noqa: BLE001 — authentication/runtime failure disables the bot.
            self.fail(error)

    async def stop(self) -> None:
        if self._stop_task is None:
            self._stop_task = asyncio.create_task(self._shutdown())
        await asyncio.shield(self._stop_task)

    async def _shutdown(self) -> None:
        self.closing = True
        self._cancel = True
        current = asyncio.current_task()
        for task in (self._start_task, self._pass_task, self._refresh_task):
            if task is not None and task is not current and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        try:
            await self.runtime.close()
        finally:
            if self.store:
                self.store.release()
            self.running = False
            if not self.failed:
                self.emit(p.BotStatus(False, "Bot stopped"))
