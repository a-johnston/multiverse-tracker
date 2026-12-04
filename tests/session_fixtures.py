"""Shared session-process fixtures and helpers for integration tests."""

import asyncio
import json
import os
import shutil
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from multiverse_tracker.paths import HOME_ENV
from multiverse_tracker.session import protocol as p

FIXTURES = Path(__file__).parent / "fixtures"


class SessionProcess:
    def __init__(self, process, stderr_task, errors, folder, folder_snapshot):
        self.process = process
        self.stderr_task = stderr_task
        self.errors = errors
        self.history = []
        self.folder = folder
        self.folder_snapshot = folder_snapshot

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
async def session_factory(ap_home, ap_folder, ap_version, tmp_path):
    sessions = []

    async def make(
        *,
        players=FIXTURES / "players",
        world=True,
        printing=False,
        slow=False,
        fast_reconnect=False,
    ):
        home = tmp_path / f"home-{len(sessions)}"
        home.mkdir()
        folder = home / "Archipelago"
        folder.mkdir()
        shutil.copyfile(ap_folder / "manifest.json", folder / "manifest.json")
        (folder / "worlds").mkdir()
        (home / "settings.json").write_text(json.dumps({"archipelago_dir": str(folder)}))
        source_dir = f"archipelago-{ap_version}"
        (home / source_dir).symlink_to(ap_home / source_dir, target_is_directory=True)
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
        folder_snapshot = {
            str(p.relative_to(folder)): (p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else None) for p in folder.rglob("*")
        }
        entry = (
            [str(Path(__file__).with_name("ap_process.py")), "fast-reconnect-session"]
            if fast_reconnect
            else ["-m", "multiverse_tracker.session"]
        )
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            *entry,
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

        session = SessionProcess(process, asyncio.create_task(drain()), errors, folder, folder_snapshot)
        sessions.append(session)
        return session

    yield make
    for session in sessions:
        await session.close()


class WebHostServer(ThreadingHTTPServer):
    room_state: SimpleNamespace


@pytest.fixture
def webhost_server_factory(local_server):
    """Recorded-shape WebHost data, pointing room resolution at the real websocket server."""

    servers = []

    def make(ports=None):
        state = SimpleNamespace(ports=ports or [local_server.port], requests=0)
        server = WebHostServer(("127.0.0.1", 0), Handler)
        server.room_state = state
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        servers.append((server, thread))
        state.url = f"http://127.0.0.1:{server.server_port}/room/test-room"
        return state

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args):
            pass

        def do_GET(self):
            if self.path.startswith("/room/"):
                raw = {}
            elif self.path.startswith("/api/room_status/"):
                state = cast(WebHostServer, self.server).room_state
                port = state.ports[min(state.requests, len(state.ports) - 1)]
                state.requests += 1
                raw = {
                    "last_port": port,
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

    yield make
    for server, thread in servers:
        server.shutdown()
        server.server_close()
        thread.join()


@pytest.fixture
def webhost_server(webhost_server_factory):
    return webhost_server_factory().url


@pytest.fixture
async def session(session_factory):
    return await session_factory()


@pytest.fixture
async def fast_reconnect_session(session_factory):
    return await session_factory(fast_reconnect=True)


async def connect(session, server):
    await session.send(p.Connect(server.address, "Alice", ""))
    return await session.expect(p.Connected)
