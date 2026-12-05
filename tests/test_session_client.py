import asyncio
import threading

import pytest

from multiverse_tracker.ap.bootstrap import APPROVED, activate, ensure_archipelago
from multiverse_tracker.engine.logic import LogicEngine
from multiverse_tracker.engine.snapshot import (
    Entry,
    GoMode,
    LocationGroup,
    ReceivedItem,
    Snapshot,
)
from multiverse_tracker.session import protocol as p
from multiverse_tracker.session.runner import LogicRunner


class FakeEngine(LogicEngine):
    def __init__(self):
        self.calls = []
        self.error = None
        self.started = threading.Event()
        self.release = threading.Event()
        self.release.set()

    def evaluate(self, *args, **kwargs):
        self.calls.append(args)
        self.started.set()
        assert self.release.wait(5)
        if self.error:
            raise self.error
        return Snapshot(
            (Entry(123, "Free", "Menu", LocationGroup.default),),
            frozenset({123}),
            frozenset(),
            1,
            GoMode.no,
            1,
        )

    def apply_found_entrances(self, slot_name, key, value):
        self.calls.append(("entrance", slot_name, key, value))


@pytest.fixture
async def client(ap_home, ap_folder):
    activate(ensure_archipelago(ap_home, "0.6.8", APPROVED), ap_home, ap_folder)
    from multiverse_tracker.session.client import SessionClient

    messages = []
    engine = FakeEngine()
    runner = LogicRunner()
    ctx = SessionClient(engine, messages.append, runner)
    ctx.slot, ctx.team, ctx.game, ctx.connection.slot_name = 1, 0, "MVT Test World", "Alice"
    ctx.connection.logic.loaded = True
    ctx.connection.race_known = True
    ctx.server_locations = {123, 124}
    ctx.missing_locations = {123}
    ctx.checked_locations = {124}
    ctx.stored_data[ctx.hint_key] = []
    yield ctx, engine, messages
    engine.release.set()
    await ctx.shutdown()
    await runner.close()


@pytest.fixture
async def real_client(engine):
    from multiverse_tracker.session.client import SessionClient

    messages = []
    runner = LogicRunner()
    ctx = SessionClient(engine, messages.append, runner)
    ctx.slot, ctx.team, ctx.game, ctx.connection.slot_name = 1, 0, "MVT Test World", "Alice"
    yield ctx, engine, messages
    await ctx.shutdown()
    await runner.close()


async def test_stale_room_startup_gives_up_readably(client):
    from multiverse_tracker.session.client import ROOM_START_ATTEMPTS
    from multiverse_tracker.webhost import RoomRef

    ctx, _, messages = client
    ctx._room = RoomRef("https://example.invalid", "room")
    ctx._room_attempts = ROOM_START_ATTEMPTS - 1
    ctx.disconnected_intentionally = False
    await ctx.connection_closed()
    assert ctx.disconnected_intentionally
    assert messages[-1] == p.Status("error", "The room didn't start; try again in a minute.")


async def test_assignment_restoration_replaces_previous_seed(real_client):
    ctx, engine, _ = real_client
    original = engine.world("Alice")
    engine.assign("Alice", "Bob")
    engine.load_slot("Alice", "MVT Test World", {}, None)
    assert engine.world("Alice") is not original
    ctx.connection.assignments = {}  # A different seed has no saved mapping.
    ctx.server_locations = set(engine.location_ids("Alice"))
    await ctx._load(ctx.connection.logic)
    assert ctx.connection.logic.loaded and engine.world("Alice") is original


async def test_obsolete_assignment_does_not_block_other_slots(real_client):
    ctx, engine, messages = real_client
    ctx.connection.assignments = {"Bob": "Removed YAML"}
    ctx.server_locations = set(engine.location_ids("Alice"))
    await ctx._load(ctx.connection.logic)
    assert ctx.connection.logic.loaded
    assert any(isinstance(m, p.Problem) and m.kind == "assignment" for m in messages)
    assert ctx.connection.assignments == {}


async def test_race_mode_and_unknown_race_mode_do_not_evaluate(client):
    ctx, engine, messages = client
    ctx.connection.race_known = False
    await ctx.update()
    ctx.connection.race_known = True
    ctx.stored_data["_read_race_mode"] = True
    ctx.on_package("Retrieved", {"keys": {"_read_race_mode": True}})
    await ctx.update()
    assert engine.calls == []
    assert any(isinstance(m, p.Problem) and m.kind == "race_mode" for m in messages)
    assert next(m for m in messages if isinstance(m, p.SnapshotMsg)).entries == []


async def test_race_enabled_during_evaluation_drops_result(client):
    ctx, engine, messages = client
    engine.release.clear()
    task = asyncio.create_task(ctx.update())
    await asyncio.to_thread(engine.started.wait, 3)
    ctx.stored_data["_read_race_mode"] = True
    engine.release.set()
    await task
    assert not any(isinstance(m, p.SnapshotMsg) for m in messages)


async def test_disconnect_during_evaluation_drops_result(client):
    ctx, engine, messages = client
    engine.release.clear()
    task = asyncio.create_task(ctx.update())
    await asyncio.to_thread(engine.started.wait, 3)
    await ctx.disconnect()
    engine.release.set()
    await task
    assert not any(isinstance(m, p.SnapshotMsg) for m in messages)


async def test_waits_for_entrance_data_and_applies_before_evaluating(client):
    ctx, engine, messages = client
    ctx.connection.logic.entrance_keys = ("found_0_1",)
    await ctx.update()
    assert not engine.calls
    ctx.stored_data["found_0_1"] = ["Door"]
    await ctx.update()
    assert engine.calls[0] == ("entrance", "Alice", "found_0_1", ["Door"])
    assert isinstance(messages[0], p.SnapshotMsg)
    await ctx.update()
    assert sum(call[0] == "entrance" for call in engine.calls) == 1
    ctx.stored_data["found_0_1"] = ["Door", "Other Door"]
    await ctx.update()
    assert sum(call[0] == "entrance" for call in engine.calls) == 2


async def test_snapshot_inputs_and_hints_use_real_location_ids(client):
    ctx, engine, messages = client
    ctx.items_received = [(7770000, 123, 1, 1)]
    ctx.connection.ignored = {999}
    ctx.connection.manual = ["Lamp"]
    ctx.stored_data[ctx.hint_key] = [
        {
            "location": 123,
            "finding_player": 1,
            "receiving_player": 1,
            "item": 7770000,
            "found": False,
            "status": 30,
            "entrance": "",
        },
        {
            "location": 124,
            "finding_player": 1,
            "receiving_player": 1,
            "item": 7770001,
            "found": True,
            "status": 40,
            "entrance": "",
        },
        {
            "location": 125,
            "finding_player": 2,
            "receiving_player": 1,
            "item": 7770000,
            "found": False,
            "status": 30,
            "entrance": "",
        },
    ]
    from NetUtils import NetworkSlot, SlotType

    ctx.slot_info[1] = NetworkSlot("Alice", ctx.game, SlotType.player)
    ctx.slot_info[2] = NetworkSlot("Bob", ctx.game, SlotType.player)
    await ctx.update()
    name, items, missing, ignored, manual, hinted = engine.calls[-1]
    assert name == "Alice" and items == [ReceivedItem(7770000, 123, 1, 1)]
    assert missing == {123} and ignored == {999} and manual == ["Lamp"] and hinted == {123}
    rows = next(m.rows for m in messages if isinstance(m, p.Hints))
    assert [(r["location"], r["logic"]) for r in rows] == [
        (123, "In logic"),
        (124, "Found"),
        (125, "Other world"),
    ]


async def test_logic_failure_becomes_problem_and_does_not_drop_network(client):
    ctx, engine, messages = client
    from multiverse_tracker.engine.logic import EngineError

    await ctx.update()
    assert ctx.connection.logic.snapshot is not None
    messages.clear()
    ctx.connection.assignments = {"Alice": "Alice (selected.yaml)"}
    engine.error = EngineError("unknown item id 999")
    await ctx.update()
    await ctx.update()
    (problem,) = [m for m in messages if isinstance(m, p.Problem)]
    assert problem.kind == "logic_error" and "unknown item id 999" in problem.message
    assert "evaluation for Alice" in problem.message and "selected.yaml" in problem.message
    (unavailable,) = [m for m in messages if isinstance(m, p.SnapshotMsg)]
    assert not unavailable.logic_available and unavailable.entries == []
    assert ctx.slot == 1 and ctx.connection.logic.snapshot is None
    engine.error = None
    await ctx.update()
    assert ctx.connection.logic.evaluation_error is None and ctx.connection.logic.snapshot is not None


async def test_broken_options_display_keeps_player_metadata(real_client, monkeypatch):
    ctx, engine, _ = real_client

    def fail(_):
        raise ValueError("custom option cannot be rendered")

    monkeypatch.setattr(engine, "options_summary", fail)
    meta = await ctx.logic.player_metadata("Alice", "Alice")
    assert meta["locations"] == engine.location_ids("Alice") and meta["yaml"].endswith("alice.yaml")
    assert "Options summary unavailable: ValueError: custom option cannot be rendered" == meta["options"]


async def test_broken_world_hook_reports_setup_failure(real_client, monkeypatch):
    ctx, engine, messages = real_client

    async def fail(*_):
        raise KeyError("bad entrance key")

    monkeypatch.setattr(ctx.logic, "load", fail)
    ctx.server_locations = set(engine.location_ids("Alice"))
    await ctx._load(ctx.connection.logic, start_monitor=False)
    assert ctx.connection.logic.problem is not None and not ctx.connection.logic.loaded
    (problem,) = [m for m in messages if isinstance(m, p.Problem)]
    assert problem.kind == "generation_failed" and "bad entrance key" in problem.message
    assert "Logic setup for Alice" in problem.message
    assert not any(isinstance(m, p.Printed) and "Logic ready" in str(m.parts) for m in messages)


async def test_admin_detection(client):
    ctx, _, messages = client
    ctx.on_print_json({"data": [{"text": "Login successful. You can now issue server side commands."}]})
    assert p.AdminState(True) in messages and ctx.connection.admin
    ctx.on_print({"text": "You must first login using !admin login [password]"})
    assert messages[-2] == p.AdminState(False) and not ctx.connection.admin
    ctx.on_print({"text": "Login successful."})
    ctx.on_print_json({"data": [{"text": "Logout successful. You can no longer issue server side commands."}]})
    assert messages[-2] == p.AdminState(False) and not ctx.connection.admin
    ctx.on_print({"text": "Login successful."})
    await ctx.disconnect()
    assert not ctx.connection.admin and p.AdminState(False) in messages[-3:]


async def test_print_json_resolves_ids_preserves_color_without_mutating_packet(client):
    ctx, _, messages = client
    from NetUtils import NetworkSlot, SlotType

    ctx.slot_info[1] = NetworkSlot("Alice", ctx.game, SlotType.player)
    packet = {
        "data": [{"type": "item_id", "text": "7770000", "player": 1, "flags": 1}],
        "type": "Hint",
    }
    ctx.on_print_json(packet)
    assert messages[-1].parts == [{"type": "text", "text": "Cave Key", "player": 1, "flags": 1, "color": "plum"}]
    assert packet["data"][0]["text"] == "7770000"


async def test_large_names_are_sent_once_not_on_every_snapshot(client):
    ctx, _, messages = client
    ctx.item_names.update_game(ctx.game, {f"Item {i}": 9000000 + i for i in range(20000)})
    ctx._send_names()
    names = next(m for m in messages if isinstance(m, p.Names))
    assert len(names.items) >= 20000
    assert p.Message.from_json(names.to_json()) == names
    ctx._send_names()
    await ctx.update()
    await ctx.update()
    assert sum(isinstance(m, p.Names) for m in messages) == 1


async def test_successful_reconstruction_reports_logic_ready(client):
    ctx, _, messages = client
    await ctx.update()
    snapshot = next(m for m in messages if isinstance(m, p.SnapshotMsg))
    assert snapshot.logic_available
    assert [m for m in messages if isinstance(m, p.Printed)] == [p.Printed([{"text": "Logic ready for Alice."}], "tracker")]


async def test_explain_commands_blocked_in_race_mode(client):
    ctx, engine, messages = client
    ctx.stored_data["_read_race_mode"] = True
    for command in ["/explain Free", "/explain_more Free", "/get_logical_path Free"]:
        ctx.processor(command)
    await asyncio.sleep(0)
    assert not engine.calls
    assert all("Race Mode" in str(m.parts) for m in messages)


async def test_hint_priority_sends_real_ids_only_for_unfound_recipient_hints(client):
    from NetUtils import NetworkSlot, SlotType

    ctx, _, messages = client
    ctx.slot_info[1] = NetworkSlot("Alice", ctx.game, SlotType.player)
    ctx.slot_info[2] = NetworkSlot("Bob", ctx.game, SlotType.player)
    ctx.slot_info[3] = NetworkSlot("Group", ctx.game, SlotType.group, [1, 2])
    sent = []

    async def send(messages):
        sent.extend(messages)

    ctx.send_msgs = send
    ctx.stored_data[ctx.hint_key] = [
        {"location": i, "finding_player": finder, "receiving_player": recipient, "item": 7770000, "found": found, "status": 0}
        for i, (finder, recipient, found) in enumerate([(2, 1, False), (1, 2, False), (2, 3, False), (2, 1, True)], start=123)
    ]
    ctx._send_hints()
    assert [r["can_edit_priority"] for r in messages[-1].rows] == [True, False, True, False]
    for i, finder in enumerate((2, 1, 2, 2, 2), start=123):
        await ctx.handle(p.SetHintStatus(finder, i, 30))
    for invalid in (40, 999):
        await ctx.handle(p.SetHintStatus(2, 123, invalid))
    await asyncio.sleep(0)
    assert sent == [
        {"cmd": "UpdateHint", "player": 2, "location": 123, "status": 30},
        {"cmd": "UpdateHint", "player": 2, "location": 125, "status": 30},
    ]


async def test_local_slot_data_preview_uses_live_connection_without_webhost(client):
    from NetUtils import NetworkSlot, SlotType

    ctx, _, messages = client
    ctx.slot_info[1] = NetworkSlot("Alice", ctx.game, SlotType.player)
    ctx.connection.slot_data = {"no_logic": 1}

    async def preview(name, game, data, slot, team, progress):
        assert (name, game, data, slot, team) == ("Alice", ctx.game, {"no_logic": 0}, 1, 0)
        assert progress.locations == frozenset(ctx.server_locations)
        assert progress.checked == frozenset(ctx.checked_locations)
        return {"in_logic": 1, "glitched": 0, "excluded": 0}, "Some worlds may ignore these overrides."

    ctx.logic.preview_slot_data = preview
    await ctx.handle(p.RequestSlotData(1, 1))
    assert messages[-1] == p.SlotData(1, {"no_logic": 1})
    await ctx.handle(p.PreviewSlotData(2, 1, {"no_logic": 0}))
    await asyncio.sleep(0)
    assert isinstance(messages[-1], p.SlotDataPreview) and messages[-1].counts["in_logic"] == 1
    assert ctx.connection.slot_data == {"no_logic": 1}


async def test_keep_alive_keeps_running_so_dead_links_are_noticed(client):
    ctx, _, _ = client
    await asyncio.sleep(0)
    assert not ctx.keep_alive_task.done()


async def test_reconnect_delay_doubles_up_to_five_minutes(client):
    ctx, _, _ = client
    assert ctx.current_reconnect_delay == 5
    delays = []
    for _ in range(12):
        ctx.current_reconnect_delay *= 2  # what CommonClient's server_loop does after each failure
        delays.append(ctx.current_reconnect_delay)
    assert delays[:3] == [10, 20, 40] and delays[-1] == 300
    ctx.current_reconnect_delay = ctx.starting_reconnect_delay  # what a successful connection does
    assert ctx.current_reconnect_delay == 5


async def test_own_hint_shows_unknown_until_logic_is_known(client):
    ctx, _, messages = client
    from NetUtils import NetworkSlot, SlotType

    ctx.slot_info[1] = NetworkSlot("Alice", ctx.game, SlotType.player)
    ctx.stored_data[ctx.hint_key] = [
        {
            "location": 123,
            "finding_player": 1,
            "receiving_player": 1,
            "item": 7770000,
            "found": False,
            "status": 30,
            "entrance": "",
        }
    ]
    ctx._send_hints()
    assert [r["logic"] for r in messages[-1].rows] == ["Unknown"]
    ctx.connection.logic.snapshot = Snapshot((), frozenset(), frozenset(), 0, GoMode.no, 0)
    ctx._send_hints()
    assert [r["logic"] for r in messages[-1].rows] == ["Not in logic"]
    ctx.stored_data["_read_race_mode"] = True
    ctx._send_hints()
    assert [r["logic"] for r in messages[-1].rows] == ["Unknown"]


async def test_other_players_hints_use_their_evaluated_logic(client):
    ctx, _, messages = client
    from NetUtils import NetworkSlot, SlotType

    ctx.slot_info[1] = NetworkSlot("Alice", ctx.game, SlotType.player)
    ctx.slot_info[2] = NetworkSlot("Bob", ctx.game, SlotType.player)
    ctx.stored_data[ctx.hint_key] = [
        {
            "location": loc,
            "finding_player": 2,
            "receiving_player": 1,
            "item": 7770000,
            "found": False,
            "status": 0,
            "entrance": "",
        }
        for loc in (5, 6, 7)
    ]
    ctx._send_hints()
    assert [r["logic"] for r in messages[-1].rows] == ["Other world"] * 3
    ctx.players.state.snapshots[2] = Snapshot((), frozenset({5}), frozenset({6}), 0, GoMode.no, 0)
    ctx._send_hints()
    assert [r["logic"] for r in messages[-1].rows] == ["In logic", "Glitched", "Not in logic"]
    ctx.stored_data["_read_race_mode"] = True
    ctx._send_hints()
    assert [r["logic"] for r in messages[-1].rows] == ["Other world"] * 3


async def test_closing_players_stops_the_monitor_and_its_labels(client):
    ctx, _, messages = client
    from multiverse_tracker.webhost import RoomRef

    started = []
    ctx.players.start = lambda room, tracker="": started.append(room)
    ctx.connection.identified, ctx._room = True, RoomRef("https://host", "r")
    ctx.players.state.snapshots[2] = Snapshot((), frozenset({5}), frozenset(), 0, GoMode.no, 0)
    await ctx.handle(p.SetPlayersEnabled(False))
    assert not ctx.players.enabled and ctx.players.state.snapshots == {} and ctx.players.state.room is None
    assert isinstance(messages[-1], p.Hints)  # Labels are re-sent without other players' logic.
    await ctx.handle(p.SetPlayersEnabled(True))
    assert ctx.players.enabled and started == [ctx._room]
    await ctx.handle(p.SetPlayersEnabled(True))
    assert started == [ctx._room]  # No restart when nothing changed.


async def test_seed_commands_after_disconnect_are_friendly(client):
    from multiverse_tracker.session.commands import NOT_LOADED

    ctx, _, messages = client
    ctx.connection.ignored = {123}
    await ctx.disconnect()
    await ctx.connection_closed()
    messages.clear()
    for command in ("/list_ignored", "/ignore Free", "/manually_collect Lamp"):
        ctx.processor(command)
    assert [m.parts[0]["text"] for m in messages if isinstance(m, p.Printed)] == ["No ignored locations", NOT_LOADED, NOT_LOADED]
