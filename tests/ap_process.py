"""Test-only subprocess entry point for real generation and servers."""

import json
import os
import runpy
import sys
import zipfile
from pathlib import Path

from multiverse_tracker.ap.bootstrap import activate
from multiverse_tracker.ap.install import read_version

home = Path(os.environ["MULTIVERSE_TRACKER_HOME"])
folder = Path(json.loads((home / "settings.json").read_text())["archipelago_dir"])
# The parent fixture already fetched and verified this version.
ap = home / f"archipelago-{read_version(folder)}"
activate(ap, home, folder)
mode, *args = sys.argv[1:]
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
