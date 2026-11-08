"""Check against the same verified Archipelago source used at runtime, without importing it."""

import subprocess
import sys
from pathlib import Path

from multiverse_tracker.ap.bootstrap import APPROVED, AP_VERSION, ensure_archipelago

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    # pyproject.toml also exposes this cache to editor/standalone ty invocations.
    # Never activate AP here: type checking must not execute third-party worlds.
    ensure_archipelago(ROOT / ".cache", AP_VERSION, APPROVED)
    return subprocess.run(
        [sys.executable, "-m", "ty", "check", "--error-on-warning", ".", *sys.argv[1:]],
        cwd=ROOT,
        check=False,
    ).returncode


if __name__ == "__main__":
    raise SystemExit(main())
