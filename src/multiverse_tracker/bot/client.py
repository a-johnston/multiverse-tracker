"""Imported only after bootstrap. Bot connections reuse session networking, not UI."""

from __future__ import annotations

import copy
from typing import TYPE_CHECKING, Any, ClassVar, cast

from multiverse_tracker.engine.logic import LogicEngine
from multiverse_tracker.session.client import SessionClient

if TYPE_CHECKING:
    from multiverse_tracker.bot.runner import BotRunner


class BotSlotClient(SessionClient):
    extra_tags: ClassVar[frozenset[str]] = SessionClient.extra_tags | {"MVTBot"}
    watch_bk = False

    def __init__(self, owner: BotRunner, name: str) -> None:
        self.owner, self.name = owner, name
        self.count_excluded = owner.settings.count_excluded
        self._last_checks: set[int] = set()
        self.revision = 0
        super().__init__(cast(LogicEngine, owner.engine), lambda message: owner.client_event(name, message), owner.logic)

    def _send_names(self) -> None:
        pass

    def _send_hints(self) -> None:
        pass

    def persist_seed_data(self) -> None:
        pass

    async def update(self) -> None:
        # Never let local tracker state influence the bot's stuck count.
        self.ignored.clear()
        self.manual.clear()
        await super().update()

    def on_package(self, cmd: str, args: dict[str, Any]) -> None:
        self.revision += 1
        if cmd == "Connected":
            # An auto-reconnect keeps stored_data. Until the server's fresh copy arrives, these could
            # say a pending hint never landed, or that a player who has since finished hasn't.
            self.stored_data.pop(self.hint_key, None)
            self.stored_data.pop(f"_read_client_status_{self.team}_{self.slot}", None)
        super().on_package(cmd, args)
        if cmd == "Connected":
            self.ignored.clear()
            self.manual.clear()
            self._last_checks = set(self.checked_locations)
            self.set_notify(f"_read_client_status_{self.team}_{self.slot}")
        elif cmd == "RoomUpdate":
            if self.checked_locations - self._last_checks and self.slot is not None:
                self.owner.presence.on_check(self.slot)
            self._last_checks = set(self.checked_locations)

    def on_print_json(self, args: dict[str, Any]) -> None:
        text = self.rawjsontotextparser(copy.deepcopy(args["data"]))
        self.owner.server_output(self.name, text, args)

    def on_print(self, args: dict[str, Any]) -> None:
        self.owner.server_output(self.name, args["text"], {"type": "CommandResult"})
