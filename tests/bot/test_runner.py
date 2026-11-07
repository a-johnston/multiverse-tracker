import asyncio
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest

from multiverse_tracker.ap.runtime import Candidate, DeliveryResult, Hint, SlotObservation
from multiverse_tracker.ap.stock import StockRuntime
from multiverse_tracker.bot.policy import HintPass
from multiverse_tracker.bot.runner import BotRunner
from multiverse_tracker.bot.store import StateError
from multiverse_tracker.session import protocol as p

FIXTURES = Path(__file__).parents[1] / "fixtures"


async def until(fn, timeout=15):
    async def wait():
        while not fn():
            await asyncio.sleep(0.02)

    await asyncio.wait_for(wait(), timeout)


class FakeRuntime:
    def __init__(self, config, changed, output):
        self.config, self.changed, self.output = config, changed, output
        self.views = [
            SlotObservation(n, "seed", 0, i, 1, True, True, 0, verified=True, receivers=frozenset({i}))
            for i, n in enumerate(("Alice", "Bob"), 1)
        ]
        self.sent = []
        self.outcomes = []
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.release.set()
        self.closed = False
        self.before_send = lambda: None

    async def start(self):
        self.changed()

    def observations(self):
        return list(self.views)

    def change(self, name, **kwargs):
        self.views = [replace(v, **kwargs) if v.name == name else v for v in self.views]
        self.changed()

    async def candidates(self, name, revision):
        view = next(v for v in self.views if v.name == name)
        open_items = {h.item for h in view.hints}
        return [Candidate(i, f"Item {i}", 2) for i in (7, 8, 9) if i not in open_items]

    async def request_hint(self, name, item, revision, *, allowed):
        if not allowed():
            return DeliveryResult("rejected")
        self.before_send()
        self.started.set()
        await self.release.wait()
        self.sent.append((name, item))
        outcome = self.outcomes.pop(0) if self.outcomes else "confirmed"
        if outcome == "confirmed":
            view = next(v for v in self.views if v.name == name)
            hint = Hint(item, 2, 100 + len(view.hints), view.number)
            self.change(name, hints=(*view.hints, hint), revision=view.revision + 1)
        return DeliveryResult(outcome)

    async def admin(self, command):
        self.output("admin", "Players: Alice, Bob")
        return DeliveryResult("confirmed")

    async def close(self):
        self.closed = True


@pytest.fixture
async def bot(tmp_path):
    events = []
    runner = BotRunner(
        "1234", "private-admin", "/players", store_dir=tmp_path, on_event=events.append, runtime_factory=FakeRuntime
    )
    await runner.start()
    await runner._refresh()
    yield runner, events
    await runner.stop()


async def test_start_never_sends_without_a_pass(bot):
    runner, _ = bot
    await asyncio.sleep(0.05)
    assert runner.runtime.sent == []


async def test_round_robin_bounded_pass_and_no_spoiler_preview(bot):
    runner, events = bot
    assert "Item 7" not in str(runner.rows())
    await runner.run_pass(HintPass(hints_per_player=2))
    assert runner.runtime.sent == [("Alice", 7), ("Bob", 7), ("Alice", 8), ("Bob", 8)]
    status = [e for e in events if isinstance(e, p.BotPassStatus)][-1]
    assert status == p.BotPassStatus(False, 4, 4, 4, 0, 0, "Pass complete")
    assert all(row["reserved"] == row["hints_used"] == 2 for row in runner.rows())


async def test_selected_scope_stuck_filter_and_opt_out(bot):
    runner, _ = bot
    runner.runtime.change("Alice", count=5)
    await runner.run_pass(HintPass(("Alice",)))
    assert not runner.runtime.sent
    await runner.run_pass(HintPass(("Alice",), only_stuck=False))
    assert runner.runtime.sent == [("Alice", 7)]
    await runner.set_opted_out("Alice", True)
    await runner.run_pass(HintPass(("Alice",), only_stuck=False))
    assert len(runner.runtime.sent) == 1
    await runner.run_pass(HintPass())
    assert runner.runtime.sent[-1] == ("Bob", 7)


async def test_allowance_is_live_and_no_overlapping_passes(bot):
    runner, events = bot
    runner.runtime.release.clear()
    first = asyncio.create_task(runner.run_pass(HintPass(("Alice",), hints_per_player=3, allowance=1)))
    await runner.runtime.started.wait()
    await runner.run_pass(HintPass())
    assert "already running" in str(events)
    runner.runtime.release.set()
    await first
    assert runner.runtime.sent == [("Alice", 7)]
    await runner.run_pass(HintPass(("Alice",), allowance=2))
    assert runner.runtime.sent[-1] == ("Alice", 8)


async def test_cancel_settles_active_delivery_and_skips_unsent_hints(bot):
    runner, events = bot
    runner.runtime.release.clear()
    task = asyncio.create_task(runner.run_pass(HintPass(hints_per_player=3)))
    await runner.runtime.started.wait()
    runner.cancel_pass()
    runner.runtime.release.set()
    await task
    assert runner.runtime.sent == [("Alice", 7)]
    assert [e for e in events if isinstance(e, p.BotPassStatus)][-1].message == "Pass cancelled"


async def test_durable_intent_precedes_network_and_uncertainty_is_not_retried(bot):
    runner, _ = bot

    def check_intent():
        record = runner.store.load(0, 1)
        assert record.pending_item == 7 and record.reserved == 1 and record.hints_used == 0

    runner.runtime.before_send = check_intent
    runner.runtime.outcomes = ["uncertain"]
    await runner.run_pass(HintPass(("Alice",), hints_per_player=3))
    assert runner.runtime.sent == [("Alice", 7)]
    assert runner.rows()[0]["state"] == "Uncertain delivery"
    await runner.acknowledge_pending("Alice")
    assert runner.store.load(0, 1).reserved == 1
    assert runner.store.load(0, 1).pending_item is None
    assert len(runner.runtime.sent) == 1


async def test_stop_during_delivery_preserves_intent_without_automatic_resume(bot, tmp_path):
    runner, _ = bot
    runner.runtime.release.clear()
    task = asyncio.create_task(runner.run_pass(HintPass()))
    await runner.runtime.started.wait()
    await runner.stop()
    assert task.cancelled()
    record = runner.store.load(0, 1)
    assert record.reserved == 1 and record.pending_item == 7
    resumed = BotRunner("1234", "pw", "/players", store_dir=tmp_path, runtime_factory=FakeRuntime)
    try:
        await resumed.start()
        await resumed._refresh()
        await asyncio.sleep(0.05)
        assert not cast(FakeRuntime, resumed.runtime).sent
        assert resumed.records[0, 1].pending_item == 7
    finally:
        await resumed.stop()


async def test_rejected_before_send_refunds_reservation(bot):
    runner, _ = bot
    runner.runtime.outcomes = ["rejected"]
    await runner.run_pass(HintPass(("Alice",)))
    assert runner.store.load(0, 1).reserved == 0
    assert runner.store.load(0, 1).pending_item is None


async def test_changed_inputs_during_ranking_drop_candidate(bot):
    runner, _ = bot
    original = runner.runtime.candidates

    async def stale(name, revision):
        candidates = await original(name, revision)
        runner.runtime.change(name, revision=revision + 1)
        return candidates

    runner.runtime.candidates = stale
    await runner.run_pass(HintPass())
    assert not runner.runtime.sent


async def test_race_and_unvalidated_logic_are_explicit_gates(bot):
    runner, _ = bot
    runner.runtime.change("Alice", verified=False)
    await runner.run_pass(HintPass(("Alice",)))
    assert not runner.runtime.sent
    await runner.run_pass(HintPass(("Alice",), allow_unvalidated=True))
    assert len(runner.runtime.sent) == 1
    runner.runtime.change("Bob", race=True)
    await runner.run_pass(HintPass(only_stuck=False, allow_unvalidated=True, include_go_mode=True))
    assert len(runner.runtime.sent) == 1


async def test_ranking_failure_isolated_to_one_recipient(bot):
    runner, events = bot
    original = runner.runtime.candidates

    async def broken(name, revision):
        if name == "Alice":
            raise RuntimeError("world error")
        return await original(name, revision)

    runner.runtime.candidates = broken
    await runner.run_pass(HintPass())
    assert runner.runtime.sent == [("Bob", 7)] and not runner.failed
    assert "world error" in str(events)


async def test_state_failure_disables_and_releases_runtime(bot, monkeypatch):
    runner, _ = bot

    def broken(*args):
        raise StateError("unreadable")

    monkeypatch.setattr(runner.store, "save", broken)
    await runner.run_pass(HintPass())
    await until(lambda: runner.runtime.closed)
    assert runner.failed and not runner.runtime.sent and runner.store._lock is None


async def test_secret_redaction_and_admin_interface(bot):
    runner, events = bot
    runner.output("log", "private-admin")
    await runner.admin("/players")
    assert "private-admin" not in str(events)
    assert p.BotAdminOutput("Players: Alice, Bob") in events


async def test_restart_reconciles_group_hint_without_resuming_pass(tmp_path):
    events = []
    first = BotRunner("1234", "pw", "/players", store_dir=tmp_path, runtime_factory=FakeRuntime)
    await first.start()
    await first._refresh()
    record = first.records[0, 1]
    record.reserved, record.pending_item, record.pending_seen = 1, 7, [[2, 99]]
    assert first.store is not None
    first.store.save(0, 1, record)
    await first.stop()
    second = BotRunner("1234", "pw", "/players", store_dir=tmp_path, runtime_factory=FakeRuntime, on_event=events.append)
    runtime = cast(FakeRuntime, second.runtime)
    runtime.change("Alice", hints=(Hint(7, 2, 99, 99, True),), receivers=frozenset({1, 99}))
    try:
        await second.start()
        await second._refresh()
        assert second.records[0, 1].pending_item == 7  # old hint isn't confirmation
        runtime.change("Alice", hints=(Hint(7, 2, 100, 99),))
        await second._refresh()
        assert second.records[0, 1].hints_used == second.records[0, 1].reserved == 1
        assert second.records[0, 1].pending_item is None
        assert not runtime.sent and "not resumed" in str(events)
    finally:
        await second.stop()


@pytest.fixture
async def stock_bot(local_server, ap_home, tmp_path):
    events = []
    runner = BotRunner(local_server.address, "testpass", FIXTURES / "players", store_dir=tmp_path / "bot", on_event=events.append)
    runtime = cast(StockRuntime, runner.runtime)
    runtime.admin_session.reply_seconds = 0.1
    runtime.confirm_seconds = 1
    await runner.start()
    await until(lambda: len(runner.rows()) == 2 and all(v.ready for v in runner.runtime.observations()))
    yield runner, events
    await runner.stop()


@pytest.mark.integration
async def test_real_stock_pass_admin_confirmation_reconnect_and_exclusion(stock_bot, local_server):
    runner, events = stock_bot
    await asyncio.sleep(0.1)
    assert all(row["hints_used"] == 0 for row in runner.rows())
    # Default refuses unvalidated reconstruction, even when manually initiated.
    await runner.run_pass(HintPass(only_stuck=False))
    assert all(row["hints_used"] == 0 for row in runner.rows())
    await runner.run_pass(HintPass(("Alice",), only_stuck=False, allow_unvalidated=True))
    assert runner.rows()[0]["hints_used"] == 1
    await runner.admin("/players")
    assert "players of 2 connected" in str(events)
    assert "testpass" not in str(events)
    await runner.set_opted_out("Alice", True)
    await asyncio.to_thread(local_server.stop)
    await until(lambda: not any(v.connected for v in runner.runtime.observations()))
    await asyncio.to_thread(local_server.start)
    await until(lambda: all(v.ready for v in runner.runtime.observations()), timeout=30)
    assert runner.rows()[0]["hints_used"] == 1 and runner.rows()[0]["opted_out"]
    await runner.run_pass(HintPass(only_stuck=False, allow_unvalidated=True))
    assert runner.rows()[1]["hints_used"] == 1


@pytest.mark.integration
async def test_second_stock_bot_refused_and_wrong_admin_password_fails_closed(stock_bot, local_server, tmp_path):
    first, _ = stock_bot
    other = BotRunner(local_server.address, "testpass", FIXTURES / "players", store_dir=first.store_dir)
    try:
        await other.start()
        await until(lambda: other.failed)
    finally:
        await other.stop()
    events = []
    wrong = BotRunner(
        local_server.address, "do-not-leak", FIXTURES / "players", store_dir=tmp_path / "wrong", on_event=events.append
    )
    cast(StockRuntime, wrong.runtime).admin_session.reply_seconds = 1
    try:
        await wrong.start()
        await until(lambda: all(v.ready for v in wrong.runtime.observations()))
        await wrong.run_pass(HintPass(("Alice",), only_stuck=False, allow_unvalidated=True))
        await until(lambda: wrong.failed)
        assert "do-not-leak" not in str(events)
        assert wrong.records[0, 1].hints_used == 0
    finally:
        await wrong.stop()


@pytest.mark.integration
async def test_stock_safeguards_and_item_link_confirmation(stock_bot, monkeypatch):
    from NetUtils import NetworkSlot, SlotType

    runner, _ = stock_bot
    runtime = runner.runtime
    client = runtime.clients["Alice"]
    client.view = replace(client.view, mismatch=True)
    await runner.run_pass(HintPass(("Alice",), only_stuck=False, allow_unvalidated=True))
    assert runner.records[0, 1].reserved == 0
    client.view = replace(client.view, mismatch=False)
    client.stored_data["_read_race_mode"] = True
    assert not runtime.usable("Alice", client.revision)
    client.stored_data["_read_race_mode"] = False
    client.slot_info[99] = NetworkSlot("Link", client.game, SlotType.group, [client.slot])

    # Delivery uses the live group membership, not only the receiver slot.
    async def deliver(command):
        item = int(command.rsplit(" ", 1)[1])
        client.stored_data[client.hint_key] = [
            {
                "item": item,
                "finding_player": 2,
                "location": 500,
                "receiving_player": 99,
                "found": False,
            }
        ]
        return DeliveryResult("confirmed")

    monkeypatch.setattr(runtime, "admin", deliver)
    await runner.run_pass(HintPass(("Alice",), only_stuck=False, allow_unvalidated=True))
    assert runner.records[0, 1].hints_used == 1


@pytest.mark.integration
async def test_room_password_is_separate_from_admin_password(ap_home, server_factory, tmp_path):
    server = server_factory(password="room-secret")
    events = []
    runner = BotRunner(
        server.address,
        "testpass",
        FIXTURES / "players",
        room_password="room-secret",
        store_dir=tmp_path / "state",
        on_event=events.append,
    )
    runtime = cast(StockRuntime, runner.runtime)
    runtime.admin_session.reply_seconds = 0.1
    try:
        await runner.start()
        await until(lambda: len(runner.rows()) == 2 and all(v.ready for v in runtime.observations()))
        await runner.run_pass(HintPass(("Alice",), only_stuck=False, allow_unvalidated=True))
        assert runner.records[0, 1].hints_used == 1
        assert "room-secret" not in str(events) and "testpass" not in str(events)
    finally:
        await runner.stop()


@pytest.mark.integration
@pytest.mark.parametrize("action", ["cancel", "opt_out"])
async def test_policy_change_during_admin_login_never_sends_hint(stock_bot, monkeypatch, action):
    runner, _ = stock_bot
    runtime = runner.runtime
    entered, release = asyncio.Event(), asyncio.Event()
    original = runtime.admin_session._exchange

    async def delayed(command, *, login=False):
        result = await original(command, login=login)
        if login:
            entered.set()
            await release.wait()
        return result

    monkeypatch.setattr(runtime.admin_session, "_exchange", delayed)
    task = asyncio.create_task(runner.run_pass(HintPass(("Alice",), only_stuck=False, allow_unvalidated=True)))
    await asyncio.wait_for(entered.wait(), 5)
    if action == "cancel":
        runner.cancel_pass()
    else:
        await runner.set_opted_out("Alice", True)
    release.set()
    await task
    record = runner.records[0, 1]
    assert record.reserved == record.hints_used == 0 and record.pending_item is None
