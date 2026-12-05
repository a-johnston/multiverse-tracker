import asyncio
import json
from email.message import Message
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast
from urllib.error import HTTPError

import pytest

from multiverse_tracker.engine.snapshot import Entry, GoMode, LocationGroup, Snapshot
from multiverse_tracker.session import protocol as p
from multiverse_tracker.session.players import PlayersMonitor
from multiverse_tracker.webhost import RoomRef

if TYPE_CHECKING:
    from multiverse_tracker.ap.logic import LogicService
    from multiverse_tracker.session.client import SessionClient


class Logic:
    def __init__(self):
        self.entries = [
            Entry(i, str(i), "Menu", group)
            for i, group in enumerate(
                [
                    LocationGroup.default,
                    LocationGroup.default,
                    LocationGroup.hinted,
                    LocationGroup.excluded,
                    LocationGroup.excluded,
                    LocationGroup.excluded,
                    LocationGroup.glitched,
                    LocationGroup.excluded_glitched,
                ]
            )
        ]
        self.assignments = {}
        self.in_logic, self.glitched = frozenset(), frozenset()
        self.evaluated = []

    async def yaml_catalog(self):
        return ["Alice", "Bob", "Dave"], {"Alice", "Bob", "Dave"}

    async def player_metadata(self, name, assigned):
        return {"yaml": f"/{assigned}.yaml", "options": "test: yes", "locations": frozenset(range(11))}

    async def load(self, *args):
        return SimpleNamespace(problem=None), ()

    async def evaluate(self, name=None, *args, **kwargs):
        if name is not None:
            self.evaluated.append(name)
        stuck = sum(entry.group in (LocationGroup.default, LocationGroup.hinted) for entry in self.entries)
        return Snapshot(tuple(self.entries), self.in_logic, self.glitched, 0, GoMode.no, stuck)

    async def best_hint_item(self, name, items, missing, open_items):
        await asyncio.sleep(0)
        return next((i for i in (101, 102) if i not in open_items), None)

    async def assign(self, name, yaml_name):
        self.assignments[name] = yaml_name


class Client:
    def __init__(self):
        self.messages, self.sent = [], []
        self.slot_info = {
            i: SimpleNamespace(name=name, game="Game", type=1) for i, name in enumerate(["Alice", "Bob", "Carol"], 1)
        }
        self.slot, self.team = 1, 0
        snapshot = Snapshot((), frozenset(), frozenset(), 0, GoMode.no, 0)
        logic = SimpleNamespace(loaded=True, problem=None, snapshot=snapshot, evaluation_error=None, entrance_keys=())
        self.connection = SimpleNamespace(admin=True, race_known=True, assignments={}, slot_data={}, logic=logic)
        self.checked_locations = {9}
        self.server_locations = set(range(11))
        self.stored_data = {f"_read_slot_data_{i}": {} for i in range(1, 4)}
        self.runner = SimpleNamespace(request_update=lambda: None)
        self.persisted = False

    @property
    def race_mode(self):
        return bool(self.stored_data.get("_read_race_mode"))

    def say(self, text, kind="tracker"):
        self.emit(p.Printed([{"text": text}], kind))

    def pending_entrance_keys(self):
        return ()

    def spawn(self, coroutine):
        return asyncio.create_task(coroutine)

    def emit(self, message):
        self.messages.append(message)

    def set_notify(self, *keys):
        pass

    async def send_msgs(self, messages):
        self.sent.extend(messages)

    def persist_seed_data(self):
        self.persisted = True


@pytest.fixture
async def monitor():
    client, logic = Client(), Logic()
    raw = {
        "player_items_received": [{"team": 0, "player": n, "items": []} for n in (1, 2, 3)],
        "player_checks_done": [{"team": 0, "player": n, "locations": [9]} for n in (1, 2, 3)],
        "activity_timers": [{"team": 0, "player": n, "time": None} for n in (1, 2, 3)],
        "player_locations_total": [{"team": 0, "player": n, "total_locations": 11} for n in (1, 2, 3)],
    }
    client.connection.logic.snapshot = await logic.evaluate()
    instance = PlayersMonitor(
        cast("SessionClient", client), cast("LogicService", logic), get=lambda _: json.dumps(raw).encode(), interval=3600
    )
    instance.start(RoomRef("https://host", "r"))
    # The first poll and subscriptions run as an asynchronous connection task.
    for _ in range(100):
        await asyncio.sleep(0.001)
        if instance.state.progress:
            break
    await instance.update()
    yield instance, client, logic
    instance.stop()
    await asyncio.sleep(0)


def latest(client):
    return next(m for m in reversed(client.messages) if isinstance(m, p.Players))


async def test_unmatched_slots_show_progress_and_can_be_assigned(monitor):
    instance, client, _ = monitor
    assert [r["name"] for r in latest(client).rows] == ["Alice", "Bob", "Carol"]
    row = latest(client).rows[2]
    assert (row["state"], row["in_logic"], row["checked"], row["total"]) == ("No YAML", None, 1, 11)
    assert latest(client).yaml_names == ["Alice", "Bob", "Dave"]
    await instance.assign("Carol", "Dave")
    await instance.update()
    assert latest(client).rows[2]["state"] == "Going"
    assert latest(client).rows[2]["yaml"] == "/Dave.yaml"


async def test_counts_and_state(monitor):
    instance, client, logic = monitor
    row = latest(client).rows[1]
    assert (row["in_logic"], row["glitched"], row["state"]) == (3, 1, "Going")
    assert (row["excluded"], row["ignored"], row["total"]) == (4, 0, 11)
    logic.entries = []
    instance.mark_dirty()
    await instance.update()
    assert latest(client).rows[1]["state"] == "BK"
    client.stored_data["_read_client_status_0_2"] = 30
    assert instance.on_data_storage({"_read_client_status_0_2": 30})
    await instance.update()
    assert latest(client).rows[1]["state"] == "Goal"


async def test_tracker_failure_keeps_rows(monitor):
    instance, client, _ = monitor
    before = latest(client).rows
    good = instance.get

    def failure(url):
        raise HTTPError(url, 503, "down", Message(), None)

    instance.get = failure
    await instance._poll()
    assert latest(client).rows == before
    notice = client.messages[-1]
    assert isinstance(notice, p.Printed) and notice.kind == "tracker"
    assert "503" in notice.parts[0]["text"] and "retrying" in notice.parts[0]["text"]
    messages = client.messages.copy()
    await instance._poll()
    assert client.messages == messages  # Don't repeat the warning or republish unchanged rows.
    instance.get = good
    await instance._poll()
    await instance.update()
    assert latest(client).rows == before
    instance.get = failure
    await instance._poll()
    assert client.messages[-1] == notice  # After recovery, a new outage is reported.


async def test_first_webhost_failure_still_shows_local_slot():
    client = Client()
    logic = Logic()
    client.connection.logic.snapshot = await logic.evaluate()

    def failure(url):
        raise HTTPError(url, 503, "down", Message(), None)

    instance = PlayersMonitor(cast("SessionClient", client), cast("LogicService", logic), get=failure)
    instance.start(RoomRef("https://host", "r"))
    try:
        for _ in range(100):
            await asyncio.sleep(0.001)
            if instance.state.outage_reported:
                break
        await instance.update()
        alice, bob, _ = latest(client).rows
        assert (alice["name"], alice["checked"], alice["in_logic"]) == ("Alice", 1, 3)
        assert not alice["can_hint"]
        assert (bob["state"], bob["checked"], bob["in_logic"]) == ("Waiting", None, None)
    finally:
        instance.stop()
        await asyncio.sleep(0)


async def test_hint_next_best_no_duplicate(monitor):
    instance, client, _ = monitor
    commands = await asyncio.gather(instance.hint_next_best("Alice"), instance.hint_next_best("Alice"))
    assert commands == ["!admin /hint Alice 101", "!admin /hint Alice 102"]
    assert [m["text"] for m in client.sent if m["cmd"] == "Say"] == commands
    instance.on_hints(1, [{"item": 101, "receiving_player": 1, "found": False, "location": 1, "finding_player": 2}])
    assert instance.state.pending[1] == {102}


async def test_hint_next_best_nothing_unlocks(monitor):
    instance, client, logic = monitor

    async def no_unlock(*args):
        return None

    logic.best_hint_item = no_unlock
    assert await instance.hint_next_best("Alice") is None
    assert "No item would unlock new checks for Alice." in str(client.messages[-1])


async def test_fetch_and_preview_slot_data_for_a_player_without_yaml(monitor):
    instance, client, logic = monitor
    client.connection.admin = False
    client.stored_data.pop("_read_slot_data_3")
    await instance.request_slot_data(p.RequestSlotData(1, 3))
    assert client.sent[-1] == {"cmd": "Get", "keys": ["_read_slot_data_3"]}
    server_data = {"no_logic": 1, "tricks": ["one"]}
    client.stored_data["_read_slot_data_3"] = server_data
    instance.on_data_storage({"_read_slot_data_3": server_data})
    assert client.messages[-1] == p.SlotData(1, server_data)
    state = instance.state
    live = (state.rows.copy(), state.snapshots.copy(), state.metadata.copy())

    async def preview(name, game, data, slot, team, progress):
        assert (name, game, slot, team) == ("Carol", "Game", 3, 0)
        assert data == {"no_logic": 0, "tricks": ["one"]}
        assert (progress.checked, progress.total) == (frozenset({9}), 11)
        data["tricks"].clear()  # A world consuming the copy can't edit cached slot data.
        return {"in_logic": 3}, "Some worlds may ignore these overrides."

    logic.preview_slot_data = preview
    await instance.preview_slot_data(p.PreviewSlotData(2, 3, {"no_logic": 0}))
    assert client.messages[-1] == p.SlotDataPreview(2, {"in_logic": 3}, "Some worlds may ignore these overrides.")
    assert server_data == {"no_logic": 1, "tricks": ["one"]}
    assert live == (state.rows, state.snapshots, state.metadata)
    assert all(m["cmd"] == "Get" for m in client.sent)
    await instance.preview_slot_data(p.PreviewSlotData(3, 3, {"unknown": 0}))
    assert "Override only" in client.messages[-1].message
    await instance.preview_slot_data(p.PreviewSlotData(4, 3, {"no_logic": float("inf")}))
    assert "valid JSON" in client.messages[-1].message


async def test_slot_data_and_preview_respect_race_mode(monitor):
    instance, client, logic = monitor
    client.stored_data["_read_slot_data_2"] = {"mode": 0}
    started, release = asyncio.Event(), asyncio.Event()

    async def preview(*args):
        started.set()
        await release.wait()
        return {"in_logic": 5}, "Some worlds may ignore these overrides."

    logic.preview_slot_data = preview
    task = asyncio.create_task(instance.preview_slot_data(p.PreviewSlotData(1, 2, {"mode": 1})))
    await started.wait()
    client.stored_data["_read_race_mode"] = True
    await instance.request_slot_data(p.RequestSlotData(2, 2))
    assert not client.messages[-1].values and "Race Mode" in client.messages[-1].message
    await instance.preview_slot_data(p.PreviewSlotData(3, 2, {"mode": 1}))
    assert not client.messages[-1].counts and "Race Mode" in client.messages[-1].message
    release.set()
    await task
    assert not any(isinstance(m, p.SlotDataPreview) and m.request == 1 for m in client.messages)


async def test_plain_address_shows_live_local_row():
    client = Client()
    instance = PlayersMonitor(cast("SessionClient", client), cast("LogicService", Logic()))
    instance.start(None)
    task = instance._task
    assert task is not None
    await task
    await instance.update()
    (row,) = latest(client).rows
    assert (row["name"], row["checked"], row["total"], row["can_hint"]) == ("Alice", 1, 11, False)
    client.checked_locations.add(8)
    await instance.update()
    assert latest(client).rows[0]["checked"] == 2
    instance.stop()


async def test_assign_persists_and_reloads(monitor):
    instance, client, logic = monitor
    await instance.assign("Bob", "Alice")
    assert client.connection.assignments == {"Bob": "Alice"} and client.persisted
    assert logic.assignments == {"Bob": "Alice"}
    await instance.update()
    assert latest(client).rows[1]["assigned"] == "Alice"


async def test_hint_right_after_assign_waits_for_reload(monitor):
    instance, client, _ = monitor
    await instance.assign("Bob", "Alice")
    # Metadata is dropped until the next evaluation; the row is still shown with its button.
    assert await instance.hint_next_best("Bob") is None
    assert "still loading" in str(client.messages[-1])
    await instance.update()
    assert await instance.hint_next_best("Bob") == "!admin /hint Bob 101"


async def test_race_enabled_during_evaluation_discards_players(monitor):
    instance, client, logic = monitor
    started, release = asyncio.Event(), asyncio.Event()
    original = logic.evaluate

    async def evaluate(*args, **kwargs):
        started.set()
        await release.wait()
        return await original(*args, **kwargs)

    logic.evaluate = evaluate
    client.messages.clear()
    instance.mark_dirty()
    task = asyncio.create_task(instance.update())
    await started.wait()
    client.stored_data["_read_race_mode"] = True
    release.set()
    await task
    assert not any(m.rows for m in client.messages if isinstance(m, p.Players))
    assert not instance.state.rows


async def test_race_enabled_during_ranking_sends_nothing(monitor):
    instance, client, logic = monitor
    started, release = asyncio.Event(), asyncio.Event()
    original = logic.best_hint_item

    async def slow_ranking(*args):
        started.set()
        await release.wait()
        return await original(*args)

    logic.best_hint_item = slow_ranking
    task = asyncio.create_task(instance.hint_next_best("Alice"))
    await started.wait()
    client.stored_data["_read_race_mode"] = True
    release.set()
    assert await task is None
    assert not any(m["cmd"] == "Say" for m in client.sent)


async def test_non_admin_cannot_hint(monitor):
    instance, client, _ = monitor
    client.connection.admin = False
    assert await instance.hint_next_best("Alice") is None
    assert not any(m["cmd"] == "Say" for m in client.sent)


async def test_failed_world_load_gets_an_error_row_and_is_not_retried(monitor):
    instance, client, logic = monitor
    calls = []

    async def load(*args):
        calls.append(args[0])
        return SimpleNamespace(problem="no_yaml", message="The Game world isn't installed."), ()

    logic.load = load
    instance.state.metadata.pop(2)
    instance.state.snapshots.pop(2)
    for _ in range(2):
        instance.mark_dirty()
        await instance.update()
    bob = next(r for r in latest(client).rows if r["name"] == "Bob")
    assert bob["state"] == "Error" and bob["in_logic"] is None and bob["glitched"] is None
    assert "The Game world isn't installed." in bob["options"]
    assert (bob["checked"], bob["total"]) == (1, 11)
    assert calls == ["Bob"]  # The failed load is cached, not regenerated every poll.
    assert await instance.hint_next_best("Bob") is None
    assert "didn't load" in str(client.messages[-1])
    assert instance.logic_state(2, 0) is None


async def test_own_failed_load_gets_an_error_row(monitor):
    instance, client, _ = monitor
    instance.state.metadata.pop(1)
    client.connection.logic.loaded = False
    client.connection.logic.problem = SimpleNamespace(problem="no_yaml", message="No YAML for Alice.")
    await instance.update()
    alice = latest(client).rows[0]
    assert alice["state"] == "Error" and "No YAML for Alice." in alice["options"]


async def test_local_evaluation_failure_is_visible_and_can_recover(monitor):
    instance, client, _ = monitor
    logic = client.connection.logic
    snapshot = logic.snapshot
    logic.snapshot = None
    logic.evaluation_error = "Logic evaluation failed: unknown item ID"
    await instance.update()
    alice = latest(client).rows[0]
    assert alice["state"] == "Error" and alice["options"] == logic.evaluation_error and not alice["can_hint"]
    logic.snapshot = snapshot
    logic.evaluation_error = None
    await instance.update()
    assert latest(client).rows[0]["in_logic"] == 3


async def test_evaluation_error_gets_an_error_row(monitor):
    instance, client, logic = monitor

    async def evaluate(*args, **kwargs):
        raise RuntimeError("bad rule")

    logic.evaluate = evaluate
    instance.mark_dirty()
    await instance.update()
    bob = next(r for r in latest(client).rows if r["name"] == "Bob")
    assert bob["state"] == "Error" and "RuntimeError: bad rule" in bob["options"]


async def test_assign_retries_a_failed_slot(monitor):
    instance, client, _ = monitor
    instance.state.failures[2] = "broken"
    await instance.assign("Bob", "Dave")
    assert 2 not in instance.state.failures
    await instance.update()
    assert next(r for r in latest(client).rows if r["name"] == "Bob")["state"] != "Error"


async def test_logic_state_labels_other_players_locations(monitor):
    instance, _, logic = monitor
    logic.in_logic, logic.glitched = frozenset({5}), frozenset({6})
    instance.mark_dirty()
    await instance.update()
    assert instance.logic_state(2, 5) == "In logic"
    assert instance.logic_state(2, 6) == "Glitched"
    assert instance.logic_state(2, 7) == "Not in logic"
    assert instance.logic_state(3, 5) is None  # Carol has no YAML, so no logic.


async def test_disabled_monitor_never_fetches():
    client, fetched = Client(), []

    def get(url: str) -> bytes:
        fetched.append(url)
        return b"{}"

    instance = PlayersMonitor(cast("SessionClient", client), cast("LogicService", Logic()), get=get)
    instance.enabled = False
    instance.start(RoomRef("https://host", "r"))
    await asyncio.sleep(0.01)
    assert fetched == [] and instance.state.room is None and instance._task is None
    instance.mark_dirty()
    assert await instance.update() is False


async def test_only_players_whose_inputs_changed_are_evaluated_again(monitor):
    instance, _, logic = monitor
    logic.evaluated.clear()
    await instance.update()
    assert logic.evaluated == []  # Your own row refreshes from the live snapshot; nobody else changed.
    instance.on_data_storage({"_read_hints_0_2": [], "_read_slot_data_2": {}, "unrelated": 1})
    await instance.update()
    assert logic.evaluated == ["Bob"]
    logic.evaluated.clear()
    await instance._poll()  # The same WebHost progress again.
    await instance.update()
    assert logic.evaluated == []


async def test_progress_comes_from_your_own_team():
    raw = {
        "player_items_received": [{"team": t, "player": 2, "items": []} for t in (0, 1)],
        "player_checks_done": [{"team": 0, "player": 2, "locations": [9]}, {"team": 1, "player": 2, "locations": [7, 8]}],
        "activity_timers": [{"team": t, "player": 2, "time": None} for t in (0, 1)],
        "player_locations_total": [{"team": t, "player": 2, "total_locations": 11} for t in (0, 1)],
    }
    client = Client()
    client.team = 1
    instance = PlayersMonitor(
        cast("SessionClient", client), cast("LogicService", Logic()), get=lambda _: json.dumps(raw).encode()
    )
    instance.start(RoomRef("https://host", "r"))
    try:
        await instance._poll()
        assert instance.state.progress[2].checked == frozenset({7, 8})
    finally:
        instance.stop()
        await asyncio.sleep(0)
