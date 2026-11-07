import asyncio
import json
import os
import shutil
import sys
from pathlib import Path

import pytest
import websockets

from multiverse_tracker.ap.bootstrap import AP_DIRNAME, sync_worlds
from multiverse_tracker.paths import HOME_ENV
from multiverse_tracker.session import protocol as p

FIXTURES = Path(__file__).parent / "fixtures"
pytestmark = pytest.mark.integration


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
                assert line, (
                    f"Session exited: {b''.join(self.errors).decode(errors='replace')}"
                )
                message = p.Message.from_json(line)
                self.history.append(message)
                if isinstance(message, kind) and predicate(message):
                    return message

        return await asyncio.wait_for(read(), timeout)

    async def expect_status(self, state, **kwargs):
        return await self.expect(
            p.Status, predicate=lambda message: message.state == state, **kwargs
        )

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
        assert self.process.returncode == 0, b"".join(self.errors).decode(
            errors="replace"
        )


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
        if worlds_dirs:
            (home / "settings.json").write_text(
                json.dumps({"worlds_dirs": list(worlds_dirs)})
            )
        (home / AP_DIRNAME).symlink_to(ap_home / AP_DIRNAME, target_is_directory=True)
        if world:
            source = tmp_path / f"worlds-{len(sessions)}"
            shutil.copytree(
                FIXTURES / "worlds" / "mvt_testworld", source / "mvt_testworld"
            )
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
                    "    def create_regions(self) -> None:\n"
                    '        __import__("time").sleep(1)\n',
                )
            init.write_text(text)
            sync_worlds([source], home)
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
        errors = []

        async def drain():
            while data := await process.stderr.read(65536):
                errors.append(data)

        session = SessionProcess(process, asyncio.create_task(drain()), errors)
        sessions.append(session)
        return session

    yield make
    for session in sessions:
        await session.close()


@pytest.fixture
async def session(session_factory):
    return await session_factory()


async def connect(session, server):
    await session.send(p.Connect(server.address, "Alice", ""))
    return await session.expect(p.Connected)


async def test_connect_gets_snapshot_and_names(session, local_server):
    connected = await connect(session, local_server)
    assert connected.game == "MVT Test World" and connected.name == "Alice"
    snap = await session.expect(p.SnapshotMsg)
    assert {"Free 1", "Free 2"} <= {entry["name"] for entry in snap.entries}
    assert snap.counts["total"] == 11 and snap.counts["stuck"] == 2
    # Names may precede the first snapshot; protocol consumers must tolerate either order.
    names = next((m for m in session.history if isinstance(m, p.Names)), None)
    names = names or await session.expect(p.Names)
    assert (
        "Cave Key" in names.items
        and "Free 1" in names.locations
        and "!hint" in names.commands
    )


async def test_world_print_does_not_corrupt_pipe(session_factory, local_server):
    session = await session_factory(printing=True)
    await connect(session, local_server)
    await session.expect(p.SnapshotMsg)
    assert b"generation print" in b"".join(session.errors)
    assert b"native generation print" in b"".join(session.errors)


async def test_server_loss_reports_and_reconnects(session, local_server):
    await connect(session, local_server)
    await session.expect(p.SnapshotMsg)
    await asyncio.to_thread(local_server.stop)
    await session.expect_status("disconnected")
    await asyncio.to_thread(local_server.start)
    await session.expect(p.Connected, timeout=30)
    await session.expect(p.SnapshotMsg)


@pytest.mark.parametrize("world", [True, False], ids=["no_yaml", "no_world"])
async def test_missing_logic_keeps_console_working(
    session_factory, local_server, tmp_path, world
):
    session = await session_factory(players=tmp_path / "empty-players", world=world)
    await connect(session, local_server)
    problem = await session.expect(p.Problem)
    assert problem.kind == ("no_yaml" if world else "no_world")
    assert ("yaml" if world else "world") in problem.message.lower()
    if world:
        assert "players" in problem.message.lower()
    await session.send(p.Input("!players"))
    printed = await session.expect(
        p.Printed, predicate=lambda m: "Alice" in str(m.parts)
    )
    assert printed.parts
    await session.send(p.Input("/help"))
    await session.expect(p.Printed, predicate=lambda m: "/received" in str(m.parts))


async def test_password_prompt_and_retry(session, server_factory):
    server = server_factory(password="room-secret")
    await session.send(p.Connect(server.address, "Alice", ""))
    await session.expect(p.PasswordRequired)
    await session.send(p.SubmitPassword("wrong-secret"))
    await session.expect(p.PasswordRequired)
    await session.send(p.SubmitPassword("room-secret"))
    await session.expect(p.Connected)
    await session.expect(p.SnapshotMsg)
    assert "room-secret" not in str(session.history) + b"".join(session.errors).decode(
        errors="replace"
    )
    assert "wrong-secret" not in str(session.history) + b"".join(session.errors).decode(
        errors="replace"
    )


async def test_disconnect_does_not_reconnect(session, local_server):
    await connect(session, local_server)
    await session.expect(p.SnapshotMsg)
    await session.send(p.Disconnect())
    await session.expect_status("disconnected")
    with pytest.raises(TimeoutError):
        await session.expect(p.Connected, timeout=6)


async def test_disconnect_while_password_prompt_is_pending(session, server_factory):
    server = server_factory(password="room-secret")
    await session.send(p.Connect(server.address, "Alice", ""))
    await session.expect(p.PasswordRequired)
    await session.send(p.Disconnect())
    await session.expect_status("disconnected", timeout=3)
    # A cancelled prompt must not consume the next connection's password.
    await session.send(p.Connect(server.address, "Alice", "room-secret"))
    await session.expect(p.Connected)
    await session.expect(p.SnapshotMsg)


async def test_exit_command_does_not_wait_for_stdin_to_close(session):
    await session.send(p.Input("/exit"))
    assert await asyncio.wait_for(session.process.wait(), 5) == 0


async def test_bad_input_reports_problem_without_echoing_it(session):
    session.process.stdin.write(
        b'{"type":"SubmitPassword","password":"never-log-this","extra":1}\n'
    )
    await session.process.stdin.drain()
    problem = await session.expect(p.Problem)
    assert "never-log-this" not in problem.message
    await session.send(p.Input("/help"))
    await session.expect(p.Printed, predicate=lambda m: "/received" in str(m.parts))


async def test_bk_status_is_display_only(session, local_server):
    await connect(session, local_server)
    await session.expect(p.SnapshotMsg)
    # Use a separate websocket to publish exactly the same key a bot would publish.
    from multiverse_tracker.ap.bootstrap import activate, ensure_archipelago
    from multiverse_tracker.paths import data_dir

    activate(ensure_archipelago(data_dir()), data_dir())
    import Utils
    from NetUtils import decode, encode

    async with websockets.connect("ws://" + local_server.address) as socket:
        await socket.recv()
        await socket.send(
            encode(
                [
                    {
                        "cmd": "Connect",
                        "password": "",
                        "name": "Alice",
                        "game": "",
                        "version": Utils.version_tuple,
                        "tags": ["AP", "Tracker"],
                        "items_handling": 7,
                        "uuid": "mvt-test-publisher",
                    }
                ]
            )
        )
        while not any(m["cmd"] == "Connected" for m in decode(await socket.recv())):
            pass
        status = {
            "state": "cooldown",
            "hints_used": 1,
            "cap": 10,
            "next_eligible_at": 123,
        }
        await socket.send(
            encode(
                [
                    {
                        "cmd": "Set",
                        "key": "mvt_bk_0_1",
                        "default": None,
                        "want_reply": False,
                        "operations": [{"operation": "replace", "value": status}],
                    }
                ]
            )
        )
        snap = await session.expect(
            p.SnapshotMsg, predicate=lambda m: m.bk_status is not None
        )
        assert snap.bk_status == status


async def test_console_answers_while_world_is_generating(session_factory, local_server):
    session = await session_factory(slow=True)
    await connect(session, local_server)
    await session.send(p.Input("!players"))
    await session.expect(
        p.Printed, predicate=lambda m: "Alice" in str(m.parts), timeout=1
    )
    assert not any(isinstance(m, p.SnapshotMsg) for m in session.history)
    await session.expect(p.SnapshotMsg)


async def test_embedded_admin_password_and_hint_priority(session, local_server):
    await connect(session, local_server)
    await session.expect(p.SnapshotMsg)
    await session.send(p.Input("!admin login testpass"))
    await session.expect(
        p.Printed, predicate=lambda m: "Login successful" in str(m.parts)
    )
    await session.send(p.Input("!admin /hint Alice 7770000"))
    hint_msg = await session.expect(p.Hints, predicate=lambda m: bool(m.rows))
    hint = next(row for row in hint_msg.rows if row["item"] == 7770000)
    assert hint["item_name"] == "Cave Key" and hint["location_name"]
    await session.send(p.SetHintStatus(hint["finding_player"], hint["location"], 30))
    await session.expect(
        p.Hints, predicate=lambda m: any(row["status"] == 30 for row in m.rows)
    )
    assert "testpass" not in str(session.history) + b"".join(session.errors).decode(
        errors="replace"
    )


async def test_bootstrap_failure_produces_problem_before_exit(ap_home, tmp_path):
    home = tmp_path / "bad-home"
    home.mkdir()
    (home / AP_DIRNAME).symlink_to(ap_home / AP_DIRNAME, target_is_directory=True)
    (home / "worlds").write_text("a file where the worlds folder belongs")
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "multiverse_tracker.session",
        env={**os.environ, HOME_ENV: str(home)},
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await asyncio.wait_for(process.communicate(), 10)
    messages = [p.Message.from_json(line) for line in stdout.splitlines()]
    assert process.returncode == 1
    assert any(isinstance(m, p.Problem) and m.kind == "session_error" for m in messages)
    assert b"Traceback" not in stderr


async def test_missing_worlds_folder_is_named_and_tracking_still_works(
    session_factory, local_server, tmp_path
):
    session = await session_factory(worlds_dirs=[str(tmp_path / "unplugged-drive")])
    await session.expect(p.Problem, predicate=lambda m: "unplugged-drive" in m.message)
    await connect(session, local_server)
    await session.expect(p.SnapshotMsg)
