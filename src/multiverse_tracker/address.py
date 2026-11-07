"""Normalize messy user-typed server addresses into ``host:port``."""

from __future__ import annotations

import re

__all__ = ["InvalidAddress", "normalize"]

_CONNECT_PREFIX = re.compile(r"^/connect\b\s*", re.IGNORECASE)
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")
# Tolerate copy/paste junk around a bare port; the final digit run is the port.
_PORT_TAIL = re.compile(r"(\d+)\D*$")
_BRACKETED_HOST = re.compile(r"\[[^\[\]]+\]")
_HOST_TOKEN = re.compile(r"[A-Za-z0-9_.-]+")


class InvalidAddress(ValueError):
    """Raised when text cannot be turned into a host:port address."""


def normalize(text: str, default_host: str = "archipelago.gg") -> str:
    s = text.strip()
    s = _CONNECT_PREFIX.sub("", s)
    s = _SCHEME.sub("", s)
    if "@" in s:  # strip credentials before paths, tolerating raw / and @ in passwords
        s = s.rsplit("@", 1)[1]
    s = s.split("/", 1)[0].strip()
    if s.startswith('[') and not re.match(r'^\[[^\]]+\]:', s):
        raise InvalidAddress('IPv6 addresses need a port, for example [::1]:38281.')
    match = _PORT_TAIL.search(s)
    if not match:
        raise InvalidAddress("Couldn't find a port number. Try something like archipelago.gg:38281.")
    try: port = int(match.group(1))
    except ValueError: raise InvalidAddress('Port is too long; use a number from 1 to 65535.') from None
    if not 1 <= port <= 65535:
        raise InvalidAddress(f"Port {port} is out of range; use a number from 1 to 65535.")

    prefix = s[: match.start(1)]
    if prefix and (prefix[-1].isalnum() or prefix[-1] in "._-"):
        # The digits belong to a host, as in 192.168.1.5: don't connect to port 5 of the default host.
        raise InvalidAddress("That looks like a host with no port. Try something like archipelago.gg:38281.")
    hosts = _BRACKETED_HOST.findall(prefix) if prefix.endswith(':') else []
    if not hosts and prefix.endswith(':'):
        hosts = _HOST_TOKEN.findall(prefix)
    host = hosts[-1] if hosts else default_host
    return f"{host}:{port}"
