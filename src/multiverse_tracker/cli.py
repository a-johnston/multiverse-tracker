"""Desktop launcher; help stays free of Qt and Archipelago imports."""

import argparse
import sys
from collections.abc import Sequence
from urllib.parse import unquote, urlsplit


def main(argv: Sequence[str] | None = None) -> int | None:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description="Multiverse Tracker — Archipelago tracker and hint assistant")
    if argv and argv[0] == "bot":
        parser.error("Standalone bot mode was removed. Use the Players view instead.")
    parser.add_argument("url", nargs="?")
    parser.add_argument("--name")
    parser.add_argument("--password")
    args = parser.parse_args(argv)
    address, name, password = None, args.name, args.password
    if args.url:
        address = args.url
        if args.url.startswith("archipelago://"):
            parsed = urlsplit(args.url)
            try:
                if not parsed.hostname or parsed.port is None:
                    raise ValueError
                host = f"[{parsed.hostname}]" if ":" in parsed.hostname else parsed.hostname
                address = f"{host}:{parsed.port}"
            except ValueError:
                parser.error("Invalid archipelago URL; include a hostname and port.")
            if name is None and parsed.username:
                name = unquote(parsed.username)
            if password is None and parsed.password:
                password = unquote(parsed.password)
    from multiverse_tracker.ui.app import run

    return run(address, name, password)
