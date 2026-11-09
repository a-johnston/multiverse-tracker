import argparse
import sys
from collections.abc import Sequence


def main(argv: Sequence[str] | None = None) -> int | None:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description="Multiverse Tracker — Archipelago tracker and hint assistant")
    parser.add_argument("address", nargs="?", help="room URL or host:port")
    parser.add_argument("--name", help="slot name")
    parser.add_argument("--password", help="room password")
    args = parser.parse_args(argv)

    from multiverse_tracker.ui.app import run

    return run(args.address, args.name, args.password)
