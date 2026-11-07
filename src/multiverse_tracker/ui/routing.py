"""Pure routing; never repeat a dropped credential in the notice."""

import re
import shlex
from dataclasses import dataclass, field
from typing import Literal


@dataclass(frozen=True)
class Route:
    target: Literal["session", "bot", "drop"]
    text: str = field(repr=False)
    notice: str | None = None


def route_console_input(text: str, bot_running: bool) -> Route:
    match = re.match(r"^\s*!admin\b\s*(.*)", text, re.IGNORECASE | re.DOTALL)
    if not bot_running or not match:
        return Route("session", text)
    body = match[1]
    try:
        tokens = shlex.split(body)
    except ValueError:
        tokens = body.split()
    if tokens and tokens[0].lower() in ("login", "logout"):
        return Route(
            "drop",
            "",
            "The running bot owns the admin session; use its private password field to restart it.",
        )
    return Route("bot", body)
