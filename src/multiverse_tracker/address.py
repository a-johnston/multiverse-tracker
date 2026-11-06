"""Normalize messy user-typed server addresses into ``host:port``."""

from __future__ import annotations

import re

__all__ = ["InvalidAddress", "normalize"]

_CONNECT_PREFIX = re.compile(r"^/connect\b\s*", re.IGNORECASE)
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")
# A port is a digit run at the very start or right after a colon, followed only by junk.
_PORT_TAIL = re.compile(r"(?:^|:)(\d+)\D*$")
_BRACKETED_HOST = re.compile(r"\[[^\[\]]+\]")
_HOST_TOKEN = re.compile(r"[A-Za-z0-9_.-]+")


class InvalidAddress(ValueError):
    """Raised when text cannot be turned into a host:port address."""


def normalize(text: str, default_host: str = "archipelago.gg") -> str:
    s = text.strip()
    s = _CONNECT_PREFIX.sub("", s)
    s = _SCHEME.sub("", s)
    s = s.split("/", 1)[0]  # drop any path
    if "@" in s:  # drop user:password credentials
        s = s.rsplit("@", 1)[1]
    s = s.strip()

    match = _PORT_TAIL.search(s)
    if not match:
        raise InvalidAddress(
            f"Couldn't find a port number in {text.strip()!r}. Try something like archipelago.gg:38281."
        )
    port = int(match.group(1))
    if not 1 <= port <= 65535:
        raise InvalidAddress(f"Port {port} is out of range; use a number from 1 to 65535.")

    prefix = s[: match.start(1)]
    hosts = _BRACKETED_HOST.findall(prefix)
    if not hosts:
        hosts = _HOST_TOKEN.findall(prefix)
    host = hosts[-1] if hosts else default_host
    return f"{host}:{port}"
