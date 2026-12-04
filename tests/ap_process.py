"""Test-only subprocess entry point for real generation, servers and faster reconnects."""

import json
import os
import runpy
import sys
import zipfile
from pathlib import Path

from multiverse_tracker.ap.bootstrap import activate
from multiverse_tracker.ap.install import read_version

mode, *args = sys.argv[1:]
if mode == "fast-reconnect-session":
    from unittest.mock import patch

    from multiverse_tracker.ap import bootstrap
    from multiverse_tracker.session.__main__ import main

    bootstrap_engine = bootstrap.bootstrap_engine

    def fast_bootstrap(players_dir):
        engine = bootstrap_engine(players_dir)
        from multiverse_tracker.session.client import SessionClient

        # Keep real sockets and AP reconnect scheduling, but don't wait through production backoff.
        SessionClient.starting_reconnect_delay = 1
        return engine

    sys.argv[1:] = args
    with patch.object(bootstrap, "bootstrap_engine", fast_bootstrap):
        raise SystemExit(main())

home = Path(os.environ["MULTIVERSE_TRACKER_HOME"])
folder = Path(json.loads((home / "settings.json").read_text())["archipelago_dir"])
# The parent fixture already fetched and verified this version.
ap = home / f"archipelago-{read_version(folder)}"
activate(ap, home, folder)
if mode == "generate":
    from Generate import main, mystery_argparse
    from Main import main as generate

    players, output = args
    options, seed = main(mystery_argparse(["--player_files_path", players, "--seed", "123456", "--outputpath", output]))
    options.skip_output = False
    generate(options, seed, baked_server_options={"server_password": "testpass"})
    for archive in Path(output).glob("*.zip"):
        with zipfile.ZipFile(archive) as zf:
            for member in zf.namelist():
                if member.endswith(".archipelago"):
                    zf.extract(member, output)
elif mode == "server":
    sys.argv = [str(ap / "MultiServer.py"), *args]
    runpy.run_path(str(ap / "MultiServer.py"), run_name="__main__")
else:
    raise ValueError(mode)
