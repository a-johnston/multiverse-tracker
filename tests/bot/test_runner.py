import asyncio
from dataclasses import replace
from pathlib import Path
import pytest
from multiverse_tracker.bot.runner import BotRunner, SlotView, is_eligible
from multiverse_tracker.bot.settings import BkSettings

FIXTURES = Path(__file__).parents[1] / 'fixtures'


@pytest.mark.parametrize('field', ['opted_out', 'paused', 'ut_disabled', 'race_mode', 'goal_reached', 'beaten'])
def test_each_blocker(field):
    view = SlotView(False, False, False, False, False, False, True, True)
    assert is_eligible(view) and not is_eligible(replace(view, **{field: True}))
    assert not is_eligible(replace(view, present=False)) and not is_eligible(replace(view, safety_ok=False))


async def until(fn, timeout=15):
    async def wait():
        while not fn(): await asyncio.sleep(0.02)
    await asyncio.wait_for(wait(), timeout)


@pytest.fixture
async def bot(local_server, ap_home, tmp_path):
    events = []
    runner = BotRunner(local_server.address, 'testpass', FIXTURES / 'players', None, set(),
                       tmp_path / 'bot', events.append,
                       settings=BkSettings(stuck_minutes=0, cooldown_minutes=0, tick_seconds=0.05,
                                           hint_confirm_seconds=1))
    runner.admin_session.reply_seconds = 0.1
    await runner.start()
    await until(lambda: len(runner.slots) == 2 and all(s.snapshot for s in runner.slots.values()))
    yield runner, events
    await runner.stop()


@pytest.mark.integration
async def test_grants_one_hint_and_does_not_repeat(bot, local_server):
    runner, events = bot
    # A real non-bot websocket joins after the bot, and checks the two free checks.
    import websockets
    from NetUtils import encode, decode
    import Utils
    async with websockets.connect('ws://' + local_server.address) as socket:
        await socket.recv()
        await socket.send(encode([{'cmd': 'Connect', 'password': '', 'name': 'Alice', 'game': 'MVT Test World',
                                  'version': Utils.version_tuple, 'tags': ['AP'],
                                  'items_handling': 7, 'uuid': 'real-player'}]))
        while not any(m['cmd'] == 'Connected' for m in decode(await socket.recv())): pass
        await socket.send(encode([{'cmd': 'LocationChecks', 'locations': [7770000, 7770001]}]))
        try: await until(lambda: runner.slots['Alice'].record.hints_used == 1)
        except TimeoutError: raise AssertionError((runner.rows(), runner.slots['Alice'].client.missing_locations,
                                                  runner.slots['Alice'].snapshot, runner.logic._update))
        hints = runner.slots['Alice'].client.stored_data[runner.slots['Alice'].client.hint_key]
        assert any(h['item'] == 7770000 for h in hints)
        await asyncio.sleep(0.3)
        assert runner.slots['Alice'].record.hints_used == 1
        assert (await runner.admin('/players')).ok
        await socket.send(encode([{'cmd': 'Say', 'text': '!admin login testpass'}]))
        async def logged_in():
            while True:
                for packet in decode(await socket.recv()):
                    if 'Login successful' in str(packet): return
        await asyncio.wait_for(logged_in(), 5)
        assert (await runner.admin('/players')).ok  # recovers after the other client took admin
        assert 'testpass' not in str(events)
        await asyncio.to_thread(local_server.stop)
        await until(lambda: all(s.client.slot is None for s in runner.slots.values()))
        await asyncio.to_thread(local_server.start)
        await until(lambda: all(s.snapshot for s in runner.slots.values()), timeout=30)
        assert runner.slots['Alice'].record.hints_used == 1
        assert not runner.presence.is_present(1)


@pytest.mark.integration
async def test_absent_does_not_grant_and_second_bot_refused(bot, local_server, tmp_path):
    runner, events = bot
    await asyncio.sleep(0.3)
    assert all(slot.record.hints_used == 0 for slot in runner.slots.values())
    assert all(s.client.bk_key not in s.client.stored_data_notification_keys for s in runner.slots.values())
    # No periodic Set heartbeat: unchanged policy state must not trigger server saves.
    sent = []
    client = runner.slots['Alice'].client; original = client.send_msgs
    async def spy(messages):
        sent.extend(messages); await original(messages)
    client.send_msgs = spy
    await asyncio.sleep(0.2)
    assert not any(m['cmd'] == 'Set' for m in sent)
    other_events = []
    other = BotRunner(local_server.address, 'testpass', FIXTURES / 'players', None, set(),
                      runner.store_dir, other_events.append)
    try:
        await other.start()
        await until(lambda: other.failed)
        assert 'Another bot' in str(other_events)
    finally: await other.stop()


@pytest.mark.integration
async def test_loss_reconnect_and_pause_persistence(bot, local_server):
    runner, _ = bot
    runner.set_paused('Alice', True)
    await asyncio.to_thread(local_server.stop)
    await until(lambda: all(s.client.slot is None for s in runner.slots.values()))
    assert not runner.presence.is_present(1)
    await asyncio.to_thread(local_server.start)
    await until(lambda: all(s.snapshot for s in runner.slots.values()), timeout=30)
    assert runner.slots['Alice'].record.paused
    assert all(s.record.hints_used == 0 for s in runner.slots.values())


@pytest.mark.integration
async def test_wrong_password_disables_grants_without_leaking(local_server, ap_home, tmp_path, caplog):
    events = []
    runner = BotRunner(local_server.address, 'do-not-leak-admin', FIXTURES / 'players', None, set(),
                       tmp_path / 'wrong-bot', events.append)
    runner.admin_session.reply_seconds = 0.1
    try:
        await runner.start()
        await until(lambda: all(s.snapshot for s in runner.slots.values()))
        await runner.grant_now('Alice')
        assert runner.failed and runner.slots['Alice'].record.hints_used == 0
        assert 'do-not-leak-admin' not in str(events) + caplog.text
    finally: await runner.stop()


@pytest.mark.integration
async def test_location_mismatch_blocks_grant_now(bot):
    runner, events = bot
    client = runner.slots['Alice'].client
    original = runner.engine.load_slot
    def mismatch(name, game, data, locations, **kwargs):
        return original(name, game, data, locations | {1}, **kwargs)
    runner.engine.load_slot = mismatch
    await client.connect_to(runner.address, 'Alice', '')
    await until(lambda: runner.slots['Alice'].snapshot is not None)
    await runner.grant_now('Alice')
    assert not runner.slots['Alice'].safety_ok and runner.slots['Alice'].record.hints_used == 0
    assert 'locations' in str(events)


@pytest.mark.integration
async def test_ignore_manual_and_race_cannot_fake_bk(bot):
    runner, _ = bot
    client = runner.slots['Alice'].client
    client.ignored.update(client.missing_locations); client.manual.append('Cave Key')
    await client.update()
    assert runner.slots['Alice'].snapshot.counts['stuck'] == 2
    assert not client.ignored and not client.manual
    client.stored_data['_read_race_mode'] = True
    await runner.grant_now('Alice')
    assert runner.slots['Alice'].record.hints_used == 0
    assert not runner._observation(runner.slots['Bob'], True).eligible


@pytest.mark.integration
async def test_unicode_name_with_spaces_gets_real_admin_hint(ap_home, tmp_path, server_factory):
    import os, shutil, subprocess, sys
    from multiverse_tracker.paths import HOME_ENV
    players = tmp_path / 'players'; shutil.copytree(FIXTURES / 'players', players)
    path = players / 'alice.yaml'
    name = "Zoë O'Neil"
    path.write_text(path.read_text().replace('name: Alice', 'name: "' + name + '"'))
    output = tmp_path / 'seed'; output.mkdir()
    result = await asyncio.to_thread(subprocess.run,
        [sys.executable, str(Path(__file__).parents[1] / 'ap_process.py'), 'generate', str(players), str(output)],
        env={**os.environ, HOME_ENV: str(ap_home)}, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    server = server_factory(seed=next(output.glob('*.archipelago')))
    events = []
    runner = BotRunner(server.address, 'testpass', players, None, set(), tmp_path / 'state', events.append)
    runner.admin_session.reply_seconds = 0.1
    try:
        await runner.start()
        await until(lambda: len(runner.slots) == 2 and all(s.snapshot for s in runner.slots.values()))
        await runner.grant_now(name)
        assert runner.slots[name].record.hints_used == 1
        assert 'testpass' not in str(events)
    finally:
        await runner.stop(); await asyncio.to_thread(server.stop)
