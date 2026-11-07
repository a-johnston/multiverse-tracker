import asyncio
import io
import os
import signal
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar
from unittest.mock import Mock

import pytest
from session_fixtures import recv_text
from websockets.exceptions import ConnectionClosed

from multiverse_tracker import settings
from multiverse_tracker.bot import __main__ as bot_main
from multiverse_tracker.bot.admin import AdminResult
from multiverse_tracker.bot.policy import BkState, SlotRecord
from multiverse_tracker.bot.runner import BotRunner, Slot, SlotView, is_eligible
from multiverse_tracker.bot.settings import BkSettings
from multiverse_tracker.paths import HOME_ENV
from multiverse_tracker.session import protocol as p

FIXTURES = Path(__file__).parents[1] / "fixtures"


@pytest.mark.parametrize(
    "field",
    ["opted_out", "paused", "ut_disabled", "race_mode", "goal_reached", "beaten"],
)
def test_each_blocker(field):
    view = SlotView(False, False, False, False, False, False, True)
    assert is_eligible(view) and not is_eligible(replace(view, **{field: True}))
    assert not is_eligible(replace(view, safety_ok=False))


def test_default_slot_records_are_independent():
    first, second = Slot("Alice"), Slot("Bob")
    first.record.paused = True
    assert first.record is not second.record
    assert not second.record.paused


async def until(fn, timeout=15):
    async def wait():
        while not fn():
            await asyncio.sleep(0.02)

    await asyncio.wait_for(wait(), timeout)


@pytest.fixture
async def bot(local_server, ap_home, tmp_path):
    events = []
    runner = BotRunner(
        local_server.address,
        "testpass",
        FIXTURES / "players",
        None,
        set(),
        tmp_path / "bot",
        events.append,
        settings=BkSettings(
            stuck_minutes=0,
            cooldown_minutes=0,
            tick_seconds=0.05,
            hint_confirm_seconds=1,
        ),
    )
    runner.admin_session.reply_seconds = 0.1
    await runner.start()
    await until(
        lambda: (
            len(runner.slots) == 2 and all(s.snapshot for s in runner.slots.values())
        )
    )
    yield runner, events
    await runner.stop()


@pytest.mark.integration
async def test_grants_one_hint_and_does_not_repeat(bot, local_server):
    runner, events = bot
    # A real non-bot websocket joins after the bot, and checks the two free checks.
    import Utils
    import websockets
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
                        "game": "MVT Test World",
                        "version": Utils.version_tuple,
                        "tags": ["AP"],
                        "items_handling": 7,
                        "uuid": "real-player",
                    }
                ]
            )
        )
        while not any(m["cmd"] == "Connected" for m in decode(await recv_text(socket))):
            pass
        await socket.send(
            encode([{"cmd": "LocationChecks", "locations": [7770000, 7770001]}])
        )
        try:
            await until(lambda: runner.slots["Alice"].record.hints_used == 1)
        except TimeoutError:
            raise AssertionError(
                (
                    runner.rows(),
                    runner.slots["Alice"].client.missing_locations,
                    runner.slots["Alice"].snapshot,
                    runner.logic._update,
                )
            )
        hints = runner.slots["Alice"].client.stored_data[
            runner.slots["Alice"].client.hint_key
        ]
        assert any(h["item"] == 7770000 for h in hints)
        await asyncio.sleep(0.3)
        assert runner.slots["Alice"].record.hints_used == 1
        result = await runner.admin("/players")
        assert (
            result.ok and "players of 2 connected" in result.message
        )  # the server's real reply, not just the echo
        assert "players of 2 connected" in str(
            [e for e in events if isinstance(e, p.BotAdminOutput)]
        )
        # Grants confirm through a new hint, not this flag, but the server's explanation must come back.
        refused = await runner.admin("/hint Alice No Such Item At All")
        assert "closely matches" in refused.message
        await socket.send(encode([{"cmd": "Say", "text": "!admin login testpass"}]))

        async def logged_in():
            while True:
                for packet in decode(await recv_text(socket)):
                    if "Login successful" in str(packet):
                        return

        await asyncio.wait_for(logged_in(), 5)
        assert (
            await runner.admin("/players")
        ).ok  # recovers after the other client took admin
        assert "testpass" not in str(events)
        await asyncio.to_thread(local_server.stop)
        await until(lambda: all(s.client.slot is None for s in runner.slots.values()))
        await asyncio.to_thread(local_server.start)
        await until(lambda: all(s.snapshot for s in runner.slots.values()), timeout=30)
        assert runner.slots["Alice"].record.hints_used == 1
        assert not runner.presence.is_present(1)


@pytest.mark.integration
async def test_slot_with_checks_left_gets_no_hint_and_second_bot_refused(
    bot, local_server, tmp_path
):
    runner, _events = bot
    await asyncio.sleep(0.3)
    assert all(slot.record.hints_used == 0 for slot in runner.slots.values())
    assert all(
        s.client.bk_key not in s.client.stored_data_notification_keys
        for s in runner.slots.values()
    )
    # No periodic Set heartbeat: unchanged policy state must not trigger server saves.
    sent = []
    client = runner.slots["Alice"].client
    original = client.send_msgs

    async def spy(messages):
        sent.extend(messages)
        await original(messages)

    client.send_msgs = spy
    await asyncio.sleep(0.2)
    assert not any(m["cmd"] == "Set" for m in sent)
    other_events = []
    other = BotRunner(
        local_server.address,
        "testpass",
        FIXTURES / "players",
        None,
        set(),
        runner.store_dir,
        other_events.append,
    )
    try:
        await other.start()
        await until(lambda: other.failed)
        assert "Another bot" in str(other_events)
    finally:
        await other.stop()


@pytest.mark.integration
async def test_loss_reconnect_and_pause_persistence(bot, local_server):
    runner, _ = bot
    runner.set_paused("Alice", True)
    await asyncio.to_thread(local_server.stop)
    await until(lambda: all(s.client.slot is None for s in runner.slots.values()))
    assert not runner.presence.is_present(1)
    await asyncio.to_thread(local_server.start)
    await until(lambda: all(s.snapshot for s in runner.slots.values()), timeout=30)
    assert runner.slots["Alice"].record.paused
    assert all(s.record.hints_used == 0 for s in runner.slots.values())


@pytest.mark.integration
async def test_wrong_password_disables_grants_without_leaking(
    local_server, ap_home, tmp_path, caplog
):
    events = []
    runner = BotRunner(
        local_server.address,
        "do-not-leak-admin",
        FIXTURES / "players",
        None,
        set(),
        tmp_path / "wrong-bot",
        events.append,
    )
    runner.admin_session.reply_seconds = (
        2  # only an explicit rejection is fatal, so it must have time to arrive
    )
    try:
        await runner.start()
        await until(lambda: all(s.snapshot for s in runner.slots.values()))
        await runner.grant_now("Alice")
        assert runner.failed and runner.slots["Alice"].record.hints_used == 0
        assert "do-not-leak-admin" not in str(events) + caplog.text
    finally:
        await runner.stop()


@pytest.mark.integration
async def test_location_mismatch_blocks_grant_now(bot):
    runner, events = bot
    client = runner.slots["Alice"].client
    original = runner.engine.load_slot

    def mismatch(name, game, data, locations, **kwargs):
        return original(name, game, data, locations | {1}, **kwargs)

    runner.engine.load_slot = mismatch
    await client.connect_to(runner.address, "Alice", "")
    await until(lambda: runner.slots["Alice"].snapshot is not None)
    await runner.grant_now("Alice")
    assert (
        not runner.slots["Alice"].safety_ok
        and runner.slots["Alice"].record.hints_used == 0
    )
    assert "locations" in str(events)


@pytest.mark.integration
async def test_ignore_manual_and_race_cannot_fake_bk(bot):
    runner, _ = bot
    client = runner.slots["Alice"].client
    client.ignored.update(client.missing_locations)
    client.manual.append("Cave Key")
    await client.update()
    assert runner.slots["Alice"].snapshot.counts["stuck"] == 2
    assert not client.ignored and not client.manual
    client.stored_data["_read_race_mode"] = True
    await runner.grant_now("Alice")
    assert runner.slots["Alice"].record.hints_used == 0
    assert not runner._observation(runner.slots["Bob"]).eligible


@pytest.mark.integration
async def test_unicode_name_with_spaces_gets_real_admin_hint(
    ap_home, tmp_path, server_factory
):
    import os
    import shutil
    import subprocess
    import sys

    from multiverse_tracker.paths import HOME_ENV

    players = tmp_path / "players"
    shutil.copytree(FIXTURES / "players", players)
    path = players / "alice.yaml"
    name = "Zoë O'Neil"
    path.write_text(path.read_text().replace("name: Alice", 'name: "' + name + '"'))
    output = tmp_path / "seed"
    output.mkdir()
    result = await asyncio.to_thread(
        subprocess.run,
        [
            sys.executable,
            str(Path(__file__).parents[1] / "ap_process.py"),
            "generate",
            str(players),
            str(output),
        ],
        env={**os.environ, HOME_ENV: str(ap_home)},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    server = server_factory(seed=next(output.glob("*.archipelago")))
    events = []
    runner = BotRunner(
        server.address,
        "testpass",
        players,
        None,
        set(),
        tmp_path / "state",
        events.append,
    )
    runner.admin_session.reply_seconds = 0.1
    try:
        await runner.start()
        await until(
            lambda: (
                len(runner.slots) == 2
                and all(s.snapshot for s in runner.slots.values())
            )
        )
        await runner.grant_now(name)
        assert runner.slots[name].record.hints_used == 1
        assert "testpass" not in str(events)
    finally:
        await runner.stop()
        await asyncio.to_thread(server.stop)


def _admin_output_runner(events):
    runner = BotRunner(
        "127.0.0.1:1", "hunter2", "/players", "Alice", set(), "/state", events.append
    )
    client = SimpleNamespace(team=0, slot=1)
    runner.slots["Alice"] = SimpleNamespace(client=client)
    runner.slots["Bob"] = SimpleNamespace(client=SimpleNamespace(team=0, slot=2))
    return runner


async def test_only_admin_results_reach_the_shared_console():
    events = []
    runner = _admin_output_runner(events)
    # All of these already reach the host's own session, or are bot noise.
    runner.server_output(
        "Alice",
        "Bob has joined",
        {"type": "Join", "team": 0, "slot": 2, "tags": ["AP"]},
    )
    runner.server_output(
        "Alice",
        "Bob: hello",
        {"type": "Chat", "team": 0, "slot": 2, "message": "hello"},
    )
    runner.server_output(
        "Alice", "Alice: hi", {"type": "Chat", "team": 0, "slot": 1, "message": "hi"}
    )
    runner.server_output("Alice", "Alice found a Lamp", {"type": "ItemSend"})
    runner.server_output("Bob", "Players: 2", {"type": "AdminCommandResult"})
    assert not [e for e in events if isinstance(e, p.BotAdminOutput)]
    runner.server_output("Alice", "Players: 2", {"type": "AdminCommandResult"})
    assert [e.text for e in events if isinstance(e, p.BotAdminOutput)] == ["Players: 2"]
    # Login replies, broadcasts and the masked command echo go to the Bot tab's log alone.
    events.clear()
    runner.server_output("Alice", "Login successful", {"type": "CommandResult"})
    runner.server_output(
        "Alice",
        "Alice: !admin /players",
        {"type": "Chat", "team": 0, "slot": 1, "message": "!admin /players"},
    )
    assert events == [p.BotLog("Login successful"), p.BotLog("Alice: !admin /players")]


@pytest.mark.parametrize(
    "error",
    [ConnectionError("Disconnected"), TimeoutError(), ConnectionClosed(None, None)],
)
async def test_admin_result_is_not_emitted_twice_and_failures_are_visible(error):
    events = []
    runner = _admin_output_runner(events)

    async def ok(command):
        return AdminResult(True, "Players: 2")

    runner.admin_session.run = ok
    assert (await runner.admin("/players")).ok and not events

    async def down(command):
        raise error

    runner.admin_session.run = down
    assert not (await runner.admin("/players")).ok
    assert [e.text for e in events if isinstance(e, p.BotAdminOutput)] == [
        "Admin connection unavailable"
    ]
    # A failure the server explained was already shown line by line.
    events.clear()

    async def refused(command):
        runner.server_output("Alice", "No hints found.", {"type": "AdminCommandResult"})
        return AdminResult(False, "No hints found.")

    runner.admin_session.run = refused
    assert not (await runner.admin("/hint Alice 1")).ok
    assert [e.text for e in events if isinstance(e, p.BotAdminOutput)] == [
        "No hints found."
    ]


@pytest.mark.integration
async def test_aborted_grant_has_no_retry_penalty_and_no_candidates_is_logged(
    bot, monkeypatch
):
    runner, events = bot
    slot = runner.slots["Alice"]
    slot.record.state = (
        BkState.grant
    )  # the slot has checks available, so an automatic grant no longer applies
    await runner._grant(slot, False)
    assert (
        slot.record.state == BkState.stuck
        and slot.record.retry_after == 0
        and slot.record.hints_used == 0
    )
    monkeypatch.setattr("multiverse_tracker.bot.runner.rank", lambda *a, **k: [])
    slot.record.state = BkState.grant
    await runner._grant(slot, True)
    assert slot.record.state == BkState.stuck and slot.record.retry_after > 0
    assert "no hint" in str(events)


def _offline_runner(tmp_path, events=None, opt_out=frozenset(), **kwargs):
    runner = BotRunner(
        "127.0.0.1:1",
        "hunter2",
        "/players",
        "Alice",
        opt_out,
        tmp_path / "state",
        (events if events is not None else []).append,
        **kwargs,
    )
    for number, name in enumerate(["Alice", "Bob"], 1):
        client = Mock(
            team=0,
            slot=number,
            stored_data={},
            _loaded=True,
            _race_known=True,
            checked_locations=set(),
            hint_key=f"_read_hints_0_{number}",
        )
        runner.slots[name] = Slot(name, client=client, record=SlotRecord())
    return runner


def _connected(name, number):
    return p.Connected("127.0.0.1:1", name, "Game", number, 0, "seed")


def _hint(item, receiver, finder=1, location=500, found=False):
    return {
        "receiving_player": receiver,
        "finding_player": finder,
        "location": location,
        "item": item,
        "found": found,
        "entrance": "",
        "item_flags": 1,
        "status": 0,
        "class": "Hint",
    }


@pytest.mark.integration
async def test_losing_a_bot_link_does_not_make_a_stuck_player_absent(bot, local_server):
    import Utils
    import websockets
    from NetUtils import decode, encode

    runner, _ = bot
    bob = runner.slots["Bob"]
    async with websockets.connect("ws://" + local_server.address) as socket:
        await socket.recv()
        await socket.send(
            encode(
                [
                    {
                        "cmd": "Connect",
                        "password": "",
                        "name": "Bob",
                        "game": "MVT Test World",
                        "version": Utils.version_tuple,
                        "tags": ["AP"],
                        "items_handling": 7,
                        "uuid": "real-bob",
                    }
                ]
            )
        )
        while not any(m["cmd"] == "Connected" for m in decode(await recv_text(socket))):
            pass
        await until(lambda: runner.presence.is_present(bob.number))
        await bob.client.disconnect()
        await asyncio.sleep(
            0.3
        )  # long enough for the server's Part to reach the admin connection
        assert runner.presence.is_present(bob.number)
    await until(
        lambda: not runner.presence.is_present(bob.number)
    )  # the real player's own Part still counts


async def test_losing_the_admin_link_clears_presence(tmp_path):
    runner = _offline_runner(tmp_path)
    runner.presence.on_join(2, ["AP"])
    for slot in runner.slots.values():
        slot.connected = True
    runner.client_event("Bob", p.Status("disconnected", "gone"))
    assert runner.presence.is_present(2)
    runner.client_event("Alice", p.Status("disconnected", "gone"))
    assert not runner.presence.is_present(2)


@pytest.mark.parametrize(
    "text,left",
    [
        ("Bob (Team #1) has left the game. Client(0.6.8), {'AP'}.", True),
        ("MVTBot fan (Team #1) has left the game. Client(0.6.8), {'AP'}.", True),
        (
            "Bob (Team #1) has stopped tracking the game. Client(0.6.8), {'AP', 'Tracker', 'MVTBot'}.",
            False,
        ),
    ],
)
async def test_part_is_attributed_by_the_clients_tags_not_its_alias(
    tmp_path, text, left
):
    runner = _offline_runner(tmp_path)
    runner.presence.on_join(2, ["AP"])
    runner.server_output("Alice", text, {"type": "Part", "team": 0, "slot": 2})
    assert runner.presence.is_present(2) is not left


@pytest.mark.integration
async def test_one_slots_logic_error_spares_the_others_and_clears_when_fixed(
    bot, monkeypatch
):
    runner, events = bot
    alice, bob = runner.slots["Alice"], runner.slots["Bob"]
    real = runner.engine.evaluate

    def broken(name, *args, **kwargs):
        if name == "Alice":
            raise RuntimeError("rule blew up")
        return real(name, *args, **kwargs)

    monkeypatch.setattr(runner.engine, "evaluate", broken)
    await runner._update_all()
    assert not runner.failed
    assert not runner._observation(alice).eligible and runner._observation(bob).eligible
    assert "rule blew up" in str(events)
    monkeypatch.setattr(runner.engine, "evaluate", real)
    await runner._update_all()
    assert runner._observation(alice).eligible


@pytest.mark.integration
async def test_ranking_error_costs_one_slot_not_the_bot(bot, monkeypatch):
    runner, events = bot

    def explode(*args, **kwargs):
        raise RuntimeError("ranking blew up")

    monkeypatch.setattr("multiverse_tracker.bot.runner.rank", explode)
    await runner.grant_now("Alice")
    assert not runner.failed and runner.slots["Alice"].record.hints_used == 0
    assert "ranking blew up" in str(events)
    assert runner._observation(runner.slots["Bob"]).eligible


@pytest.mark.integration
async def test_unreadable_policy_state_still_stops_the_bot(bot, monkeypatch):
    from multiverse_tracker.bot.store import StateError

    runner, _ = bot

    def corrupt(*args):
        raise StateError("unreadable")

    monkeypatch.setattr(runner.store, "save", corrupt)
    await runner.grant_now("Alice")
    await until(lambda: runner.failed)


def _deliver_to_group(client, group):
    commands = []

    async def deliver(command):
        commands.append(command)
        item = int(command.rsplit(" ", 1)[1])
        known = client.stored_data[client.hint_key]
        client.stored_data[client.hint_key] = [
            *known,
            _hint(item, group, location=500 + len(known)),
        ]
        return AdminResult(True, "")

    return commands, deliver


@pytest.mark.integration
async def test_item_link_hint_counts_once_and_is_treated_as_open(bot):
    from NetUtils import NetworkSlot, SlotType

    runner, _ = bot
    slot = runner.slots["Alice"]
    client = slot.client
    client.slot_info[99] = NetworkSlot(
        "Link", client.game, SlotType.group, [client.slot]
    )
    commands, runner.admin = _deliver_to_group(client, 99)
    await runner.grant_now("Alice")
    assert len(commands) == 1 and slot.record.hints_used == 1
    await runner.grant_now("Alice")
    assert len(commands) == 2 and commands[0] != commands[1]


@pytest.mark.integration
async def test_restart_confirms_a_new_item_link_hint(bot):
    from NetUtils import NetworkSlot, SlotType

    runner, _ = bot
    slot = runner.slots["Alice"]
    client = slot.client
    client.slot_info[99] = NetworkSlot(
        "Link", client.game, SlotType.group, [client.slot]
    )
    client.stored_data[client.hint_key] = [_hint(7770000, 99)]
    slot.record.pending_item = 7770000
    slot.record.state = BkState.grant
    await until(lambda: slot.record.state == BkState.cooldown)
    assert slot.record.hints_used == 1


@pytest.mark.integration
async def test_restart_does_not_count_an_older_hint_for_the_same_item(bot):
    runner, _ = bot
    slot = runner.slots["Alice"]
    client = slot.client
    client.stored_data[client.hint_key] = [
        _hint(7770000, client.slot, location=500, found=True)
    ]
    slot.record.pending_item = 7770000
    slot.record.pending_seen = [[1, 500]]
    slot.record.state = BkState.grant
    await until(lambda: slot.record.state != BkState.grant)
    assert slot.record.hints_used == 0 and slot.record.retry_after > 0


@pytest.mark.integration
async def test_auto_reconnect_forgets_stale_hint_and_status_data(bot, monkeypatch):
    from multiverse_tracker.session.client import SessionClient

    runner, _ = bot
    client = runner.slots["Alice"].client
    status_key = f"_read_client_status_{client.team}_{client.slot}"
    client.stored_data[client.hint_key] = ["stale"]
    client.stored_data[status_key] = 0
    monkeypatch.setattr(SessionClient, "on_package", lambda self, cmd, args: None)
    client.on_package("Connected", {})
    assert (
        client.hint_key not in client.stored_data
        and status_key not in client.stored_data
    )


async def test_cli_opt_out_lasts_one_run(tmp_path):
    first = _offline_runner(tmp_path, opt_out={"Alice"})
    first.client_event("Alice", _connected("Alice", 1))
    assert first._view(first.slots["Alice"]).opted_out and first.rows()[0]["opted_out"]
    first._save(first.slots["Alice"])
    first.store.release()
    second = _offline_runner(tmp_path)
    second.client_event("Alice", _connected("Alice", 1))
    assert not second._view(second.slots["Alice"]).opted_out
    second.store.release()


async def test_tab_opt_out_still_persists(tmp_path):
    first = _offline_runner(tmp_path)
    first.client_event("Alice", _connected("Alice", 1))
    first.set_opted_out("Alice", True)
    first.store.release()
    second = _offline_runner(tmp_path)
    second.client_event("Alice", _connected("Alice", 1))
    assert second._view(second.slots["Alice"]).opted_out
    second.store.release()


async def test_pause_and_opt_out_before_first_connection_are_kept(tmp_path):
    runner = _offline_runner(tmp_path)
    runner.set_paused("Alice", True)
    runner.set_opted_out("Bob", True)
    runner.client_event("Alice", _connected("Alice", 1))
    runner.client_event("Bob", _connected("Bob", 2))
    assert runner.slots["Alice"].record.paused and runner.slots["Bob"].record.opted_out
    assert runner.store.load(0, 1).paused and runner.store.load(0, 2).opted_out
    runner.store.release()


@pytest.mark.integration
async def test_failure_releases_connections_and_lock_but_keeps_the_reason(bot):
    runner, events = bot
    runner.fail("state is broken")
    await until(
        lambda: (
            runner.store._lock is None
            and all(s.client.server is None for s in runner.slots.values())
        )
    )
    statuses = [e.message for e in events if isinstance(e, p.BotStatus)]
    assert statuses[-1] == "Bot disabled; see log."


async def test_worlds_flag_overrides_saved_folders(tmp_path, monkeypatch):
    monkeypatch.setenv(HOME_ENV, str(tmp_path))
    seen = []

    def stop_here(sources, data):
        seen.append(list(sources))
        raise RuntimeError("enough")

    monkeypatch.setattr("multiverse_tracker.ap.bootstrap.sync_worlds", stop_here)
    settings.save(
        tmp_path / "settings.json", settings.AppSettings(worlds_dirs=["/saved"])
    )
    for given, want in [(["/flag"], [Path("/flag")]), (None, [Path("/saved")])]:
        runner = BotRunner(
            "127.0.0.1:1",
            "pw",
            "/players",
            None,
            set(),
            tmp_path / "state",
            worlds_dirs=given,
        )
        await runner.start()
        assert seen[-1] == want


@pytest.mark.integration
async def test_missing_worlds_folder_is_named_and_the_bot_still_runs(
    local_server, ap_home, tmp_path
):
    events = []
    gone = tmp_path / "unplugged-drive"
    runner = BotRunner(
        local_server.address,
        "testpass",
        FIXTURES / "players",
        None,
        set(),
        tmp_path / "state",
        events.append,
        worlds_dirs=[str(gone)],
    )
    try:
        await runner.start()
        await until(
            lambda: (
                len(runner.slots) == 2
                and all(s.snapshot for s in runner.slots.values())
            )
        )
        assert not runner.failed and "unplugged-drive" in str(events)
    finally:
        await runner.stop()


class _FakeRunner:
    made: ClassVar[list] = []

    def __init__(self, *args, **kwargs):
        self.args, self.kwargs = args, kwargs
        self.finished = asyncio.Event()
        self.failed = False
        self.started = asyncio.Event()
        self.stopped = False
        _FakeRunner.made.append(self)

    async def start(self):
        self.started.set()
        await asyncio.Event().wait()  # generation that hasn't finished

    async def stop(self):
        self.stopped = True


def _headless_args(*extra):
    return bot_main.build_parser().parse_args(
        ["127.0.0.1:1", "--players-dir", "/players", *extra]
    )


async def test_interrupt_during_generation_stops_headless(monkeypatch):
    monkeypatch.setattr(bot_main, "BotRunner", _FakeRunner)
    _FakeRunner.made.clear()
    output = io.StringIO()
    task = asyncio.create_task(bot_main.run_headless(_headless_args(), "pw", output))
    await until(lambda: _FakeRunner.made and _FakeRunner.made[-1].started.is_set())
    os.kill(os.getpid(), signal.SIGINT)
    assert await asyncio.wait_for(task, 5) == 0
    assert _FakeRunner.made[-1].stopped


async def test_headless_passes_worlds_folders(monkeypatch):
    monkeypatch.setattr(bot_main, "BotRunner", _FakeRunner)
    _FakeRunner.made.clear()
    task = asyncio.create_task(
        bot_main.run_headless(
            _headless_args("--worlds-dir", "/a", "--worlds-dir", "/b"),
            "pw",
            io.StringIO(),
        )
    )
    await until(lambda: _FakeRunner.made and _FakeRunner.made[-1].started.is_set())
    assert _FakeRunner.made[-1].kwargs["worlds_dirs"] == ["/a", "/b"]
    _FakeRunner.made[-1].finished.set()
    await asyncio.wait_for(task, 5)


@pytest.mark.integration
async def test_stuck_player_who_has_left_still_gets_a_hint(bot, local_server):
    import Utils
    import websockets
    from NetUtils import decode, encode

    runner, _ = bot
    alice = runner.slots["Alice"]
    runner.set_paused("Alice", True)  # hold the hint until the player has really gone
    async with websockets.connect("ws://" + local_server.address) as socket:
        await socket.recv()
        await socket.send(
            encode(
                [
                    {
                        "cmd": "Connect",
                        "password": "",
                        "name": "Alice",
                        "game": "MVT Test World",
                        "version": Utils.version_tuple,
                        "tags": ["AP"],
                        "items_handling": 7,
                        "uuid": "real-alice",
                    }
                ]
            )
        )
        while not any(m["cmd"] == "Connected" for m in decode(await recv_text(socket))):
            pass
        await socket.send(
            encode([{"cmd": "LocationChecks", "locations": [7770000, 7770001]}])
        )
        await until(lambda: alice.snapshot and alice.snapshot.counts["stuck"] == 0)
    await until(lambda: not runner.presence.is_present(alice.number))
    runner.set_paused("Alice", False)
    await until(lambda: alice.record.hints_used == 1)
    await asyncio.sleep(0.3)
    assert alice.record.hints_used == 1  # and the usual re-arm rule still holds


@pytest.mark.integration
async def test_retrying_with_nothing_to_hint_never_touches_the_server(
    bot, local_server, monkeypatch
):
    """A Set makes the server save, and saves keep a hosted room awake, so an empty room would never sleep."""
    import Utils
    import websockets
    from NetUtils import decode, encode

    runner, _ = bot
    alice = runner.slots["Alice"]
    monkeypatch.setattr("multiverse_tracker.bot.runner.rank", lambda *a, **k: [])
    runner.set_paused("Alice", True)
    async with websockets.connect("ws://" + local_server.address) as socket:
        await socket.recv()
        await socket.send(
            encode(
                [
                    {
                        "cmd": "Connect",
                        "password": "",
                        "name": "Alice",
                        "game": "MVT Test World",
                        "version": Utils.version_tuple,
                        "tags": ["AP"],
                        "items_handling": 7,
                        "uuid": "real-alice",
                    }
                ]
            )
        )
        while not any(m["cmd"] == "Connected" for m in decode(await recv_text(socket))):
            pass
        await socket.send(
            encode([{"cmd": "LocationChecks", "locations": [7770000, 7770001]}])
        )
        await until(lambda: alice.snapshot and alice.snapshot.counts["stuck"] == 0)
    runner.set_paused("Alice", False)
    await until(
        lambda: alice.record.retry_after > 0
    )  # the first attempt found nothing, and may publish "stuck"
    await asyncio.sleep(0.1)
    sent = []
    original = alice.client.send_msgs

    async def spy(messages):
        sent.extend(messages)
        await original(messages)

    alice.client.send_msgs = spy
    first_retry = alice.record.retry_after
    await until(
        lambda: alice.record.retry_after != first_retry
    )  # cooldown is 0 here, so retries are constant
    await asyncio.sleep(0.3)
    assert not [m for m in sent if m["cmd"] == "Set"]
    assert runner.rows()[0]["state"] in ("stuck", "grant")


async def test_slot_table_shows_the_current_retry_time_without_publishing_it(tmp_path):
    runner = _offline_runner(tmp_path)
    slot = runner.slots["Alice"]
    slot.connected = True
    slot.record.state = BkState.stuck
    slot.record.retry_after = 5000.0
    runner.store = SimpleNamespace(_lock=None)
    sent = []

    async def send(messages):
        sent.extend(messages)

    slot.client.send_msgs = send
    slot.client.bk_key = "mvt_bk_0_1"
    obs = SimpleNamespace(eligible=True, now=1000.0)
    await runner._publish(slot, obs)
    assert (
        len(sent) == 1
        and sent[0]["operations"][0]["value"]["next_eligible_at"] == 5000.0
    )
    slot.record.retry_after = 9000.0
    await runner._publish(slot, obs)
    assert len(sent) == 1
    assert runner.rows()[0]["next_eligible_at"] == 9000.0
