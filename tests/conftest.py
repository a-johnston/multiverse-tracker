import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from multiverse_tracker.ap.bootstrap import ensure_archipelago, sync_worlds
from multiverse_tracker.paths import HOME_ENV

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="session")
def ap_home(request):
    """A data dir with Archipelago downloaded and the test world synced in.

    The Archipelago download is cached in pytest's cache dir, so repeated runs don't refetch it.
    """
    data = Path(request.config.cache.mkdir("multiverse-tracker-home"))
    ensure_archipelago(data)
    sync_worlds([FIXTURES / "worlds"], data)
    previous = os.environ.get(HOME_ENV)
    os.environ[HOME_ENV] = str(data)
    yield data
    if previous is None:
        del os.environ[HOME_ENV]
    else:
        os.environ[HOME_ENV] = previous


@pytest.fixture(scope="session")
def generated_seed(ap_home, tmp_path_factory):
    """A real filled two-player seed, including embedded remote-admin password."""
    output = tmp_path_factory.mktemp("seed")
    result = subprocess.run(
        [
            sys.executable,
            str(Path(__file__).with_name("ap_process.py")),
            "generate",
            str(FIXTURES / "players"),
            str(output),
        ],
        env={**os.environ, HOME_ENV: str(ap_home)},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return next(output.glob("*.archipelago"))


class LocalServer:
    def __init__(self, home, seed, log_path, password=""):
        self.home = home
        self.seed = seed
        self.password = password
        self.log_path = log_path
        self.process = None
        self._log = None
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        self.address = f"127.0.0.1:{self.port}"

    def start(self):
        self._log = self.log_path.open("ab")
        self.process = subprocess.Popen(
            [
                sys.executable,
                str(Path(__file__).with_name("ap_process.py")),
                "server",
                str(self.seed),
                "--host",
                "127.0.0.1",
                "--port",
                str(self.port),
                "--use_embedded_options",
                "--disable_save",
                "--password",
                self.password,
            ],
            env={**os.environ, HOME_ENV: str(self.home)},
            stdin=subprocess.DEVNULL,
            stdout=self._log,
            stderr=subprocess.STDOUT,
        )
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise AssertionError(self.log_path.read_text(errors="replace"))
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=0.1):
                    return
            except OSError:
                time.sleep(0.05)
        self.stop()
        raise AssertionError(
            "Local server didn't start: " + self.log_path.read_text(errors="replace")
        )

    def stop(self):
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
        if self._log is not None:
            self._log.close()


@pytest.fixture
def server_factory(ap_home, generated_seed, tmp_path):
    servers = []

    def make(password="", *, seed=None):
        server = LocalServer(
            ap_home,
            seed or generated_seed,
            tmp_path / f"server-{len(servers)}.log",
            password,
        )
        servers.append(server)
        server.start()
        return server

    yield make
    for server in servers:
        server.stop()


@pytest.fixture
def local_server(server_factory):
    return server_factory()
