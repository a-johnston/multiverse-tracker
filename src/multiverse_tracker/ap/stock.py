"""Stock-server adapter. The coordinator never sees CommonContext or world objects."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any

from multiverse_tracker.ap.runtime import Candidate, DeliveryResult, RuntimeConfig, SlotObservation, bootstrap_engine
from multiverse_tracker.bot.admin import AdminAuthError, AdminSession, hint_command
from multiverse_tracker.bot.ranking import rank
from multiverse_tracker.engine.snapshot import ReceivedItem
from multiverse_tracker.session.runner import LogicRunner

if TYPE_CHECKING:
    from multiverse_tracker.ap.observer import SlotObserver
    from multiverse_tracker.engine.logic import LogicEngine

_guard: ContextVar[tuple[str, int, Callable[[], bool]] | None] = ContextVar("hint_guard", default=None)


class _NotSent(Exception):
    """A guard refused the hint before its network side effect."""


class StockRuntime:
    def __init__(self, config: RuntimeConfig, changed: Callable[[], None], output: Callable[[str, str], None]) -> None:
        self.config, self.changed, self.output = config, changed, output
        self.engine: LogicEngine | None = None
        self.clients: dict[str, SlotObserver] = {}
        self.dirty: set[str] = set()
        self.worker = LogicRunner(self._update_dirty, on_error=lambda error: output("log", str(error)))
        self.admin_slot = config.admin_slot
        self.admin_session = AdminSession(self._send_admin, config.password)
        self.confirm_seconds = 15.0
        self._closed = False
        self._admin_lines = 0

    async def start(self) -> None:
        def load():
            engine, warning = bootstrap_engine(self.config.players_dir)
            engine.prepare()
            from multiverse_tracker.ap.observer import SlotObserver

            return engine, engine.slot_names(), warning, SlotObserver

        self.engine, names, warning, client_class = await self.worker.run(load)
        if warning:
            self.output("log", warning)
        if not names:
            raise ValueError("No usable player YAMLs. Check the players folder and installed worlds.")
        self.admin_slot = self.admin_slot or min(names)
        if self.admin_slot not in names:
            raise ValueError("The admin slot must have a YAML in the players folder.")
        for name in sorted(names):
            self.clients[name] = client_class(self, name)
        self.changed()
        for client in self.clients.values():
            await client.start()

    def observations(self) -> list[SlotObservation]:
        return [client.view for client in self.clients.values()]

    async def _update_dirty(self) -> None:
        names, self.dirty = self.dirty, set()
        for name in sorted(names):
            await self.clients[name].update()

    def usable(self, name: str, revision: int) -> bool:
        client = self.clients[name]
        return bool(
            client.revision == revision
            and client.view.ready
            and client.view.connected
            and not client.view.mismatch
            and not client.view.disabled
            and not any(c.stored_data.get("_read_race_mode") for c in self.clients.values())
        )

    async def candidates(self, name: str, revision: int) -> list[Candidate]:
        if not self.usable(name, revision):
            return []
        client = self.clients[name]
        open_items = {h.item for h in client.hints() if h.receiver in client.receivers() and not h.found}
        items = [ReceivedItem(*item) for item in client.items_received]
        assert self.engine is not None
        ranked = await self.worker.run(rank, self.engine, name, items, set(client.missing_locations), open_items)
        if not self.usable(name, revision):
            return []
        return [Candidate(r.item_id, r.name, r.unlock) for r in ranked]

    async def _send_admin(self, text: str) -> None:
        client = self.clients.get(self.admin_slot)
        if client is None or client.server is None or not client.view.connected:
            raise ConnectionError("Admin connection unavailable")
        guard = _guard.get()
        if guard is not None:
            name, revision, allowed = guard
            if not allowed() or not self.usable(name, revision):
                raise _NotSent("Pass cancelled, opted out, or inputs changed before delivery")
        await client.send_msgs([{"cmd": "Say", "text": text}])

    def server_output(self, client: SlotObserver, text: str, args: dict[str, Any]) -> None:
        if client.name != self.admin_slot:
            return
        kind = args.get("type")
        own_echo = (
            kind == "Chat"
            and args.get("slot") == client.slot
            and args.get("team") == client.team
            and str(args.get("message", "")).startswith("!admin")
        )
        if kind == "AdminCommandResult":
            self.admin_session.on_output(text)
            self._admin_lines += 1
            self.output("admin", text)
        elif kind == "CommandResult" or own_echo:
            self.admin_session.on_output(text)
            self.output("log", text)

    async def admin(self, command: str) -> DeliveryResult:
        heard = self._admin_lines
        try:
            result = await self.admin_session.run(command)
        except AdminAuthError:
            raise AdminAuthError("Admin authentication failed; stop and check the password.") from None
        except (OSError, ConnectionError):
            result = None
        # AP uses websockets exceptions outside OSError's hierarchy.
        except Exception as error:
            from websockets.exceptions import ConnectionClosed

            if not isinstance(error, ConnectionClosed):
                raise
            result = None
        if result is None:
            result_value = DeliveryResult("uncertain", "Admin connection unavailable")
        else:
            result_value = DeliveryResult("confirmed" if result.ok else "rejected", result.message)
        if result_value.outcome != "confirmed" and heard == self._admin_lines:
            self.output("admin", result_value.message)
        return result_value

    async def request_hint(self, name: str, item: int, revision: int, *, allowed: Callable[[], bool]) -> DeliveryResult:
        if not allowed() or not self.usable(name, revision):
            return DeliveryResult("rejected", "Inputs changed; run a fresh pass.")
        client = self.clients[name]
        receivers = client.receivers()
        before = {(h.finder, h.location) for h in client.hints()}
        epoch = client.epoch
        token = _guard.set((name, revision, allowed))
        try:
            result = await self.admin(hint_command(name, item))
        except _NotSent as error:
            return DeliveryResult("rejected", str(error))
        finally:
            _guard.reset(token)
        deadline = asyncio.get_running_loop().time() + self.confirm_seconds
        while client.epoch == epoch and client.view.connected:
            if any(h.item == item and h.receiver in receivers and (h.finder, h.location) not in before for h in client.hints()):
                return DeliveryResult("confirmed", "Hint appeared in server state.")
            if result.outcome != "confirmed" or asyncio.get_running_loop().time() >= deadline:
                break
            await asyncio.sleep(0.05)
        # Even a timeout/rejection in textual admin output is not proof that the
        # network side effect didn't happen. Preserve intent for reconciliation.
        return DeliveryResult("uncertain", "Delivery not confirmed; allowance reserved. No automatic retry.")

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for client in self.clients.values():
            await client.close()
        await self.worker.close()
