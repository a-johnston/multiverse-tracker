"""Normalize messy user-typed server addresses into ``host:port``."""

from __future__ import annotations

import re

__all__ = ["InvalidAddress", "normalize"]

_CONNECT_PREFIX = re.compile(r"^/connect\b\s*", re.IGNORECASE)
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")
# Copy/paste junk around a bare port is fine. Anything else has to name a host, because guessing
# the default host for unclear text connects to some other room, and the bot logs in to what it connects to.
_BARE_PORT = re.compile(r"\W*(?:port\W*)?(\d+)\W*", re.IGNORECASE)
_HOST_PORT = re.compile(r"(?:.*:)?(\[[^\[\]]+\]|[A-Za-z0-9_.-]+):(\d+)\W*")


class InvalidAddress(ValueError):
    """Raised when text cannot be turned into a host:port address."""


def normalize(text: str, default_host: str = "archipelago.gg") -> str:
    s = text.strip()
    s = _CONNECT_PREFIX.sub("", s)
    s = _SCHEME.sub("", s)
    s = _authority(s)
    if s.startswith("[") and not re.match(r"^\[[^\]]+\]:", s):
        raise InvalidAddress("IPv6 addresses need a port, for example [::1]:38281.")
    named = _HOST_PORT.fullmatch(s)
    bare = _BARE_PORT.fullmatch(s)
    if named and not named[1].isdigit():
        host, digits = named[1], named[2]
    elif bare:
        host, digits = default_host, bare[1]
    else:
        raise InvalidAddress(
            "Couldn't read a host and port. Try something like archipelago.gg:38281."
        )
    try:
        port = int(digits)
    except ValueError:
        raise InvalidAddress(
            "Port is too long; use a number from 1 to 65535."
        ) from None
    if not 1 <= port <= 65535:
        raise InvalidAddress(
            f"Port {port} is out of range; use a number from 1 to 65535."
        )
    return f"{host}:{port}"


def _authority(s: str) -> str:
    """Drop credentials and any path. A password may hold / or @, and so may a path."""
    if "@" in s:
        after_last_at = s.rsplit("@", 1)[1].split("/", 1)[0].strip()
        if _HOST_PORT.fullmatch(after_last_at):
            return after_last_at
    return s.split("/", 1)[0].rsplit("@", 1)[-1].strip()
