"""Shared session-process fixtures and helpers for integration tests."""

import asyncio
import json
import os
import shutil
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from multiverse_tracker.ap.bootstrap import AP_VERSION

AP_DIRNAME = f"archipelago-{AP_VERSION}"
from multiverse_tracker.paths import HOME_ENV
from multiverse_tracker.session import protocol as p

FIXTURES = Path(__file__).parent / "fixtures"


async def recv_text(socket) -> str:
    """AP sends JSON text frames; fail explicitly if a test receives binary data."""
    message = await socket.recv()
    assert isinstance(message, str)
    return message


class SessionProcess:
    def __init__(self, process, stderr_task, errors):
        self.process = process
        self.stderr_task = stderr_task
        self.errors = errors
        self.history = []

    async def send(self, message):
        self.process.stdin.write((message.to_json() + "\n").encode())
        await self.process.stdin.drain()

    async def expect(self, kind, timeout=15, predicate=lambda message: True):
        async def read():
            while True:
                line = await self.process.stdout.readline()
                assert line, f"Session exited: {b''.join(self.errors).decode(errors='replace')}"
                message = p.Message.from_json(line)
                self.history.append(message)
                if isinstance(message, kind) and predicate(message):
                    return message

        return await asyncio.wait_for(read(), timeout)

    async def expect_status(self, state, **kwargs):
        return await self.expect(p.Status, predicate=lambda message: message.state == state, **kwargs)

    async def close(self):
        if self.process.returncode is None:
            await self.send(p.Shutdown())
            try:
                await asyncio.wait_for(self.process.wait(), 10)
            except TimeoutError:
                self.process.kill()
                await self.process.wait()
                raise
        await self.stderr_task
        assert self.process.returncode == 0, b"".join(self.errors).decode(errors="replace")


@pytest.fixture
async def session_factory(ap_home, tmp_path):
    sessions = []

    async def make(
        *,
        players=FIXTURES / "players",
        world=True,
        printing=False,
        slow=False,
        worlds_dirs=(),
    ):
        home = tmp_path / f"home-{len(sessions)}"
        home.mkdir()
        folder = home / "Archipelago"
        folder.mkdir()
        (folder / "manifest.json").write_text('{"version": [0, 6, 8]}')
        (folder / "worlds").mkdir()
        (home / "settings.json").write_text(json.dumps({"archipelago_dir": str(folder)}))
        (home / AP_DIRNAME).symlink_to(ap_home / AP_DIRNAME, target_is_directory=True)
        if world:
            source = tmp_path / f"worlds-{len(sessions)}"
            shutil.copytree(FIXTURES / "worlds" / "mvt_testworld", source / "mvt_testworld")
            init = source / "mvt_testworld" / "__init__.py"
            text = init.read_text()
            if printing:
                text = text.replace(
                    "    def create_regions(self) -> None:\n",
                    "    def create_regions(self) -> None:\n"
                    '        print("generation print", flush=True)\n'
                    '        __import__("os").write(1, b"native generation print\\n")\n',
                )
            if slow:
                text = text.replace(
                    "    def create_regions(self) -> None:\n",
                    '    def create_regions(self) -> None:\n        __import__("time").sleep(1)\n',
                )
            init.write_text(text)
            from ap_helpers import pack_world

            (folder / "worlds" / "mvt_testworld.apworld").write_bytes(pack_world(source / "mvt_testworld"))
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "multiverse_tracker.session",
            "--players-dir",
            str(players),
            env={**os.environ, HOME_ENV: str(home)},
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            limit=16 * 1024 * 1024,
        )
        stderr = process.stderr
        assert stderr is not None
        errors = []

        async def drain():
            while data := await stderr.read(65536):
                errors.append(data)

        session = SessionProcess(process, asyncio.create_task(drain()), errors)
        sessions.append(session)
        return session

    yield make
    for session in sessions:
        await session.close()


@pytest.fixture
def webhost_server(local_server):
    """Recorded-shape WebHost data, pointing room resolution at the real websocket server."""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path.startswith("/room/"):
                raw = {}
            elif self.path.startswith("/api/room_status/"):
                raw = {
                    "last_port": local_server.port,
                    "tracker": "test-tracker",
                    "players": [["Alice", "MVT Test World"], ["Bob", "MVT Test World"]],
                }
            elif self.path.startswith("/api/static_tracker/"):
                raw = {"player_locations_total": [{"team": 0, "player": i, "total_locations": 11} for i in (1, 2)]}
            else:
                raw = {
                    "player_items_received": [{"team": 0, "player": i, "items": []} for i in (1, 2)],
                    "player_checks_done": [{"team": 0, "player": i, "locations": []} for i in (1, 2)],
                    "activity_timers": [{"team": 0, "player": i, "time": None} for i in (1, 2)],
                }
            body = json.dumps(raw).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}/room/test-room"
    server.shutdown()
    server.server_close()
    thread.join()


@pytest.fixture
async def session(session_factory):
    return await session_factory()


async def connect(session, server):
    await session.send(p.Connect(server.address, "Alice", ""))
    return await session.expect(p.Connected)
