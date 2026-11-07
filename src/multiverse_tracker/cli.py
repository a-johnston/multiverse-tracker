"""Keep help and bot dispatch free of Qt and Archipelago imports."""

import argparse
import sys
from collections.abc import Sequence
from urllib.parse import unquote, urlsplit

from multiverse_tracker.address import normalize


def main(argv: Sequence[str] | None = None) -> int | None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "bot":
        from multiverse_tracker.bot.__main__ import main as bot_main

        return bot_main(argv[1:])
    parser = argparse.ArgumentParser(description="Multiverse Tracker — Archipelago tracker and BK hint bot")
    parser.add_argument("url", nargs="?")
    parser.add_argument("--name")
    parser.add_argument("--password")
    args = parser.parse_args(argv)
    address, name, password = None, args.name, args.password
    if args.url:
        try:
            address = normalize(args.url)
        except ValueError:
            parser.error("Invalid server address; use host:port or a valid room port.")
        if "://" in args.url:
            parsed = urlsplit(args.url)
            if name is None and parsed.username:
                name = unquote(parsed.username)
            if password is None and parsed.password:
                password = unquote(parsed.password)
    from multiverse_tracker.ui.app import run

    return run(address, name, password)
