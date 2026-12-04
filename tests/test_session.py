import asyncio
import os
import sys
from pathlib import Path

import pytest
import websockets
from session_fixtures import connect, recv_text

from multiverse_tracker.ap.bootstrap import AP_DIRNAME, AP_VERSION
from multiverse_tracker.paths import HOME_ENV
from multiverse_tracker.session import protocol as p

FIXTURES = Path(__file__).parent / "fixtures"
pytestmark = pytest.mark.integration


@pytest.mark.parametrize("ap_version", ["0.6.7", AP_VERSION], indirect=True)
async def test_connect_gets_snapshot_and_names(session, local_server, ap_version):
    runtime = await session.expect(p.RuntimeInfo)
    connected = await connect(session, local_server)
    assert runtime.archipelago_version == connected.server_version == ap_version
    assert connected.game == "MVT Test World" and connected.name == "Alice"
    assert connected.seed
    snap = await session.expect(p.SnapshotMsg)
    entries = {entry["name"]: entry["group"] for entry in snap.entries}
    assert entries["Free 1"] == entries["Free 2"] == "default"
    assert "Cave 1" not in entries and any(e["name"] == "Cave 1" and e["group"] == "out_of_logic" for e in snap.out_of_logic)
    assert len(entries) + len(snap.out_of_logic) == snap.counts["total"] == 11 and snap.counts["stuck"] == 2
    assert (snap.counts["in_logic"], snap.counts["excluded"], snap.counts["ignored"]) == (2, 1, 0)
    # Names may precede the first snapshot; protocol consumers must tolerate either order.
    names = next((m for m in session.history if isinstance(m, p.Names)), None)
    names = names or await session.expect(p.Names)
    assert "Cave Key" in names.items and "Free 1" in names.locations and "!hint" in names.commands


async def test_world_print_does_not_corrupt_pipe(session_factory, local_server):
    session = await session_factory(printing=True)
    await connect(session, local_server)
    await session.expect(p.SnapshotMsg)
    assert b"generation print" in b"".join(session.errors)
    assert b"native generation print" in b"".join(session.errors)


@pytest.mark.parametrize("ap_version", ["0.6.7", AP_VERSION], indirect=True)
async def test_server_loss_reports_and_reconnects(session, local_server):
    connected = await connect(session, local_server)
    await session.expect(p.SnapshotMsg)
    await asyncio.to_thread(local_server.stop)
    await session.expect_status("disconnected")
    await asyncio.to_thread(local_server.start)
    reconnected = await session.expect(p.Connected, timeout=30)
    assert reconnected.seed == connected.seed
    await session.expect(p.SnapshotMsg)


@pytest.mark.parametrize("world", [True, False], ids=["no_yaml", "no_world"])
async def test_missing_logic_keeps_console_working(session_factory, local_server, tmp_path, world):
    session = await session_factory(players=tmp_path / "empty-players", world=world)
    await connect(session, local_server)
    problem = await session.expect(p.Problem)
    assert problem.kind == ("no_yaml" if world else "no_world")
    assert ("yaml" if world else "world") in problem.message.lower()
    if world:
        assert "players" in problem.message.lower()
    await session.send(p.Input("!players"))
    printed = await session.expect(p.Printed, predicate=lambda m: "Alice" in str(m.parts))
    assert printed.parts
    await session.send(p.Input("/help"))
    await session.expect(p.Printed, predicate=lambda m: "/received" in str(m.parts))


async def test_password_required_without_password(session, server_factory):
    server = server_factory(password="room-secret")
    await session.send(p.Connect(server.address, "Alice", ""))
    problem = await session.expect(p.Problem, predicate=lambda m: m.kind == "password")
    assert problem.message == "This room needs a password. Enter it and connect again."
    await session.expect_status("disconnected")
    await session.send(p.Connect(server.address, "Alice", "wrong-secret"))
    await session.expect(p.Problem, predicate=lambda m: m.kind == "password")
    await session.expect_status("disconnected")
    await session.send(p.Connect(server.address, "Alice", "room-secret"))
    await session.expect(p.Connected)
    await session.expect(p.SnapshotMsg)
    assert "room-secret" not in str(session.history) + b"".join(session.errors).decode(errors="replace")
    assert "wrong-secret" not in str(session.history) + b"".join(session.errors).decode(errors="replace")


async def test_disconnect_does_not_reconnect(session, local_server):
    await connect(session, local_server)
    await session.expect(p.SnapshotMsg)
    await session.send(p.Disconnect())
    await session.expect_status("disconnected")
    with pytest.raises(TimeoutError):
        await session.expect(p.Connected, timeout=6)


async def test_exit_command_does_not_wait_for_stdin_to_close(session):
    await session.send(p.Input("/exit"))
    assert await asyncio.wait_for(session.process.wait(), 5) == 0


async def test_bad_input_reports_problem_without_echoing_it(session):
    session.process.stdin.write(b'{"type":"SubmitPassword","password":"never-log-this","extra":1}\n')
    await session.process.stdin.drain()
    problem = await session.expect(p.Problem)
    assert "never-log-this" not in problem.message
    await session.send(p.Input("/help"))
    await session.expect(p.Printed, predicate=lambda m: "/received" in str(m.parts))


async def test_legacy_server_storage_cannot_certify_logic(session, local_server):
    await connect(session, local_server)
    await session.expect(p.SnapshotMsg)
    # A legacy bot's storage key is writable by any client; it must not
    # restore stale automatic-policy status or certify local reconstruction.
    # The activated fixture owns AP's process-global paths in this interpreter.
    from multiverse_tracker.ap.bootstrap import APPROVED, activate, ensure_archipelago
    from multiverse_tracker.paths import data_dir
    from multiverse_tracker.settings import load

    data = data_dir()
    activate(ensure_archipelago(data, "0.6.8", APPROVED), data, Path(load(data / "settings.json").archipelago_dir))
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
        while not any(m["cmd"] == "Connected" for m in decode(await recv_text(socket))):
            pass
        status = {
            "state": "cooldown",
            "hints_used": 1,
            "cap": 10,
            "confidence": "verified",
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
        await session.send(p.Input("/manually_collect Lamp"))
        snap = await session.expect(p.SnapshotMsg)
        assert snap.confidence == "unvalidated"


async def test_console_answers_while_world_is_generating(session_factory, local_server):
    session = await session_factory(slow=True)
    await connect(session, local_server)
    await session.send(p.Input("!players"))
    await session.expect(p.Printed, predicate=lambda m: "Alice" in str(m.parts), timeout=1)
    assert not any(isinstance(m, p.SnapshotMsg) for m in session.history)
    await session.expect(p.SnapshotMsg)


async def test_embedded_admin_password_and_hint_priority(session, local_server):
    await connect(session, local_server)
    await session.expect(p.SnapshotMsg)
    await session.send(p.Input("!admin login testpass"))
    await session.expect(p.Printed, predicate=lambda m: "Login successful" in str(m.parts))
    await session.send(p.Input("!admin /hint Alice 7770000"))
    hint_msg = await session.expect(p.Hints, predicate=lambda m: bool(m.rows))
    hint = next(row for row in hint_msg.rows if row["item"] == 7770000)
    assert hint["item_name"] == "Cave Key" and hint["location_name"] and hint["can_edit_priority"]
    await session.send(p.SetHintStatus(hint["finding_player"], hint["location"], 30))
    await session.expect(p.Hints, predicate=lambda m: any(row["status"] == 30 for row in m.rows))
    assert "testpass" not in str(session.history) + b"".join(session.errors).decode(errors="replace")


async def test_user_folder_untouched_during_full_connection(session, local_server):
    await connect(session, local_server)
    await session.expect(p.SnapshotMsg)
    await session.send(p.Disconnect())
    await session.expect_status("disconnected")
    after = {
        str(path.relative_to(session.folder)): (path.stat().st_mtime_ns, path.read_bytes() if path.is_file() else None)
        for path in session.folder.rglob("*")
    }
    assert after == session.folder_snapshot


async def test_credential_address_is_rejected_without_logging_password(session, local_server):
    address = "archipelago://Alice:room-secret@" + local_server.address
    await session.send(p.Connect(address, "Alice", ""))
    problem = await session.expect(p.Problem, predicate=lambda m: m.kind == "address")
    assert "separate" in problem.message
    assert "room-secret" not in str(session.history) + b"".join(session.errors).decode(errors="replace")
    await connect(session, local_server)
    await session.expect(p.SnapshotMsg)


async def test_room_re_resolves_stale_positive_port(session, local_server, webhost_server_factory):
    import socket

    with socket.socket() as socket_:
        socket_.bind(("127.0.0.1", 0))
        stale_port = socket_.getsockname()[1]
    web = webhost_server_factory([stale_port, local_server.port])
    await session.send(p.Connect(web.url, "Alice", ""))
    await session.expect(p.Connected, timeout=15)
    assert web.requests >= 2
    await session.expect(p.SnapshotMsg)


async def test_room_re_resolves_after_server_port_changes(session, local_server, server_factory, webhost_server_factory):
    replacement = server_factory()
    web = webhost_server_factory([local_server.port, replacement.port])
    await session.send(p.Connect(web.url, "Alice", ""))
    await session.expect(p.Connected)
    await session.expect(p.SnapshotMsg)
    await asyncio.to_thread(local_server.stop)
    await session.expect_status("disconnected")
    await session.expect(p.Connected, timeout=20)
    assert web.requests >= 2
    await session.expect(p.SnapshotMsg)


async def test_room_url_players_and_manual_admin_hint(session, webhost_server):
    await session.send(p.Connect(webhost_server, "Alice", ""))
    connected = await session.expect(p.Connected)
    assert connected.address == webhost_server
    players = await session.expect(p.Players, predicate=lambda m: len(m.rows) == 2 and all(r["can_hint"] for r in m.rows))
    assert {r["name"] for r in players.rows} == {"Alice", "Bob"}
    assert all((r["in_logic"], r["excluded"], r["ignored"], r["total"]) == (2, 1, 0, 11) for r in players.rows)
    await session.send(p.Input("!admin login testpass"))
    await session.expect(p.AdminState, predicate=lambda m: m.admin)
    await session.send(p.HintNextBest("Alice"))
    await session.expect(p.Printed, predicate=lambda m: "Cave Key" in str(m.parts))
    assert "testpass" not in str(session.history) + b"".join(session.errors).decode(errors="replace")


async def test_room_shows_slots_for_assignment_when_yamls_are_ambiguous(session_factory, webhost_server, tmp_path):
    players = tmp_path / "local-yamls"
    players.mkdir()
    text = (FIXTURES / "players" / "alice.yaml").read_text()
    for filename in ("a.yaml", "b.yaml"):
        (players / filename).write_text(text)
    session = await session_factory(players=players)
    await session.send(p.Connect(webhost_server, "Alice", ""))
    await session.expect(p.Connected)
    await session.expect(p.Problem, predicate=lambda m: m.kind == "ambiguous_yaml")
    message = await session.expect(
        p.Players, predicate=lambda m: {row["name"]: row["state"] for row in m.rows} == {"Alice": "Error", "Bob": "No YAML"}
    )
    assert message.yaml_names == ["Alice (a.yaml)", "Alice (b.yaml)"]
    await session.send(p.AssignYaml("Alice", "Alice (b.yaml)"))
    await session.expect(p.SnapshotMsg, predicate=lambda m: m.confidence == "unvalidated")
    await session.expect(
        p.Players, predicate=lambda m: any(r["name"] == "Alice" and r["yaml"].endswith("b.yaml") for r in m.rows)
    )
    await session.send(p.Input("/debug_info"))
    diagnostic = await session.expect(p.Printed, predicate=lambda m: "Selected YAML" in str(m.parts))
    assert "b.yaml" in str(diagnostic.parts) and "Local world: MVT Test World" in str(diagnostic.parts)
    await session.send(p.AssignYaml("Bob", "Alice (a.yaml)"))
    await session.expect(p.Players, predicate=lambda m: any(r["name"] == "Bob" and r["yaml"].endswith("a.yaml") for r in m.rows))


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
    assert any(isinstance(m, p.Problem) and m.kind == "archipelago_folder" for m in messages)
    assert b"Traceback" not in stderr


async def test_unapproved_version_is_reported_before_connect(tmp_path, monkeypatch):
    import io
    import json

    from multiverse_tracker.ap import bootstrap
    from multiverse_tracker.session.__main__ import serve

    folder = tmp_path / "install"
    folder.mkdir()
    (folder / "manifest.json").write_text('{"version": [9, 9, 9]}')
    (tmp_path / "settings.json").write_text(json.dumps({"archipelago_dir": str(folder)}))
    monkeypatch.setenv(HOME_ENV, str(tmp_path))

    def fetch(url, dest):
        dest.write_bytes(b"unapproved archive; must not be extracted")

    monkeypatch.setattr(bootstrap, "download", fetch)
    writer = io.StringIO()
    assert await serve(io.StringIO(""), writer, None) == 1
    messages = [p.Message.from_json(line) for line in writer.getvalue().splitlines()]
    assert any(isinstance(m, p.UnapprovedVersion) and m.version == "9.9.9" for m in messages)
    assert not any(isinstance(m, p.Connected) for m in messages)
    assert not (tmp_path / "archipelago-9.9.9").exists()
