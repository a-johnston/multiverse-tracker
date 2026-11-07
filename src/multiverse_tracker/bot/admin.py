"""One queued stock-server admin session. Never log or repr credentials."""

import asyncio
import shlex
from collections.abc import Awaitable, Callable
from dataclasses import dataclass


class AdminAuthError(Exception):
    pass


@dataclass(frozen=True)
class AdminResult:
    ok: bool
    message: str


def hint_command(player: str, item_id: int) -> str:
    return f"!admin /hint {shlex.quote(player)} {int(item_id)}"


class AdminSession:
    def __init__(self, send: Callable[[str], Awaitable[None]], password: str, reply_seconds: float = 3) -> None:
        if not password:
            raise AdminAuthError("An admin password is required.")
        self._send = send
        self._password = password
        self.reply_seconds = reply_seconds
        self._lock = asyncio.Lock()
        self._logged_in = False
        self._output: asyncio.Queue[str] | None = None

    def on_output(self, text: str) -> None:
        if self._output is not None:
            self._output.put_nowait(text.replace(self._password, "[redacted]"))

    def invalidate(self) -> None:
        self._logged_in = False
        self.on_output("Connection lost")

    async def _exchange(self, command: str, *, login: bool = False) -> AdminResult:
        queue = self._output = asyncio.Queue[str]()
        lines = []
        try:
            await self._send(command)
            deadline = asyncio.get_running_loop().time() + self.reply_seconds
            while True:
                left = deadline - asyncio.get_running_loop().time()
                if left <= 0:
                    break
                try:
                    text = await asyncio.wait_for(queue.get(), left)
                except TimeoutError:
                    break
                lines.append(text)
                if text.startswith(
                    (
                        "Password incorrect",
                        "Sorry, Remote administration is disabled",
                        "Remote administration is disabled",
                    )
                ):
                    self._logged_in = False
                    raise AdminAuthError("Admin authentication failed or remote administration is disabled.")
                if text.startswith("You must first login"):
                    self._logged_in = False
                    return AdminResult(False, "Login required")
                if text.startswith("Connection lost"):
                    return AdminResult(False, "Admin connection lost")
                if login and text.startswith("Login successful"):
                    self._logged_in = True
                    return AdminResult(True, "Admin authenticated")
            # Silence isn't a rejection: a slow room or a closing socket looks the same, so the next command retries.
            if login:
                return AdminResult(
                    False,
                    "Admin login was not confirmed; will try again on the next command.",
                )
            message = "\n".join(lines)
            return AdminResult(
                bool(lines) and not any(line.startswith(("No hints found", "Could not find command")) for line in lines),
                message or "No server response",
            )
        finally:
            self._output = None

    async def run(self, command: str) -> AdminResult:
        command = command.strip()
        command = command.removeprefix("!admin ")
        try:
            tokens = shlex.split(command)
        except ValueError:
            return AdminResult(False, "Invalid admin command quoting.")
        if (
            not tokens
            or not tokens[0].startswith("/")
            or (tokens[0].lower() == "/option" and len(tokens) > 1 and tokens[1].lower() == "server_password")
        ):
            return AdminResult(
                False,
                "Use an admin /command; login and password changes are managed privately.",
            )
        async with self._lock:
            if not self._logged_in:
                login = await self._exchange("!admin login " + self._password, login=True)
                if not login.ok:
                    return login
            result = await self._exchange("!admin " + command)
            if result.message == "Login required":
                login = await self._exchange("!admin login " + self._password, login=True)
                if not login.ok:
                    return login
                result = await self._exchange("!admin " + command)
            return result
