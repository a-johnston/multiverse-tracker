"""Headless multi-slot orchestration. No AP imports until start(), and no Qt."""
from __future__ import annotations
import asyncio
import time
from contextvars import ContextVar
from dataclasses import dataclass, asdict
from pathlib import Path
from multiverse_tracker.address import normalize
from multiverse_tracker.bot.settings import DEFAULTS
from multiverse_tracker.bot.policy import (SlotRecord, BkState, Observation, step, confirm_grant,
                                           fail_grant, force_grant, reset_cooldown)
from multiverse_tracker.bot.store import BotStateStore
from multiverse_tracker.bot.presence import PresenceTracker
from multiverse_tracker.bot.admin import AdminSession, AdminResult, AdminAuthError, hint_command
from multiverse_tracker.bot.ranking import rank
from multiverse_tracker.engine.snapshot import ReceivedItem
from multiverse_tracker.session.runner import LogicRunner
from multiverse_tracker.session import protocol as p


_grant_context = ContextVar('mvt_grant_context', default=None)


@dataclass(frozen=True)
class SlotView:
    opted_out: bool
    paused: bool
    ut_disabled: bool
    race_mode: bool
    goal_reached: bool
    beaten: bool
    safety_ok: bool
    present: bool


def is_eligible(view):
    return (not any((view.opted_out, view.paused, view.ut_disabled, view.race_mode, view.goal_reached, view.beaten))
            and view.safety_ok and view.present)


@dataclass
class Slot:
    name: str
    client: object = None
    record: SlotRecord = None
    snapshot: p.SnapshotMsg | None = None
    safety_ok: bool = True
    ut_disabled: bool = False
    connected: bool = False
    team: int | None = None
    number: int | None = None


class BotRunner:
    def __init__(self, address, password, players_dir, admin_slot=None, opt_out=frozenset(), store_dir=None,
                 on_event=lambda event: None, settings=DEFAULTS):
        if not password: raise AdminAuthError('An admin password is required.')
        self.address = normalize(address); self._password = password; self.players_dir = Path(players_dir)
        self._admin_explicit = admin_slot is not None; self._skipped = set()
        self._announced = False; self._slot_total = 0; self._admin_lines = 0
        self.admin_slot = admin_slot; self.opt_out = set(opt_out); self.settings = settings
        from multiverse_tracker.paths import data_dir
        self.store_dir = Path(store_dir) if store_dir is not None else data_dir() / 'bot'
        self.on_event = on_event; self.slots = {}; self.engine = None; self.store = None; self.seed = None
        self.presence = PresenceTracker('MVTBot'); self.logic = LogicRunner(self._update_all, on_error=self.fail)
        self.admin_session = AdminSession(self._send_admin, password)
        self.failed = False; self.running = False; self.finished = asyncio.Event()
        self._start_task = None; self._tick_task = None; self._grants = {}; self._published = {}; self._stopping = False

    def emit(self, event):
        def clean(value):
            if isinstance(value, str): return value.replace(self._password, '[redacted]')
            if isinstance(value, list): return [clean(v) for v in value]
            if isinstance(value, dict): return {k: clean(v) for k, v in value.items()}
            return value
        self.on_event(type(event)(**clean(asdict(event))))

    def log(self, text): self.emit(p.BotLog(str(text)))

    def fail(self, error):
        self.failed = True; self.log(f'Bot disabled: {error}'); self.emit(p.BotStatus(False, 'Bot disabled; see log.'))
        self.finished.set()

    async def start(self):
        if self.running: return
        self._start_task = asyncio.current_task()
        try:
            def bootstrap():
                from multiverse_tracker.ap.bootstrap import ensure_archipelago, activate, sync_worlds
                from multiverse_tracker.paths import data_dir
                from multiverse_tracker.settings import load
                from multiverse_tracker.engine.logic import LogicEngine
                data = data_dir(); config = load(data / 'settings.json')
                sync_worlds([Path(path) for path in config.worlds_dirs], data)
                activate(ensure_archipelago(data), data)
                from multiverse_tracker.bot.client import BotSlotClient
                engine = LogicEngine(self.players_dir); engine.prepare()
                return engine, sorted(engine.slot_names()), BotSlotClient
            self.engine, names, client_class = await self.logic.run(bootstrap)
            if not names: raise ValueError(f'No usable player YAMLs in {self.players_dir}. Check worlds and YAML errors.')
            self.admin_slot = self.admin_slot or names[0]
            if self.admin_slot not in names: raise ValueError('The admin slot must have a YAML in the players folder.')
            self._slot_total = len(names)
            self.running = True; self.emit(p.BotStatus(True, 'Bot connecting'))
            for name in names:
                slot = self.slots[name] = Slot(name, record=SlotRecord())
                slot.client = client_class(self, name)
                await slot.client.connect_to(self.address, name, '')
            self._tick_task = asyncio.create_task(self._ticks(), name='BK ticks')
        except Exception as error:
            self.fail(error)
            await self.stop()

    def client_event(self, name, event):
        slot = self.slots[name]
        if isinstance(event, p.Connected):
            try:
                if self.seed is not None and event.seed != self.seed:
                    raise ValueError('Room seed changed; restart the bot to load the new seed safely.')
                if self.store is None:
                    self.seed = event.seed; self.store = BotStateStore(self.store_dir, self.seed); self.store.acquire()
                slot.team, slot.number = event.team, event.slot
                slot.record = self.store.load(event.team, event.slot)
                slot.record.opted_out |= name in self.opt_out
                slot.connected = True; slot.safety_ok = True; slot.ut_disabled = False; slot.snapshot = None
                self.log(f'{name}: connected')
                if not self._announced and all(s.connected or s.name in self._skipped for s in self.slots.values()) \
                        and len(self.slots) == self._slot_total:
                    self._announced = True; self.emit(p.BotStatus(True, 'Bot running'))
            except Exception as error: self.fail(error)
        elif isinstance(event, p.Status) and event.state == 'disconnected':
            if slot.connected:
                self.presence.reset()
                if name == self.admin_slot: self.admin_session.invalidate()
                slot.snapshot = None; slot.connected = False
                slot.record.last_tick = None; slot.record.was_eligible = False
                self.log(f'{name}: disconnected; websocket reconnect will retry without waking the room.')
        elif isinstance(event, p.SnapshotMsg): slot.snapshot = event
        elif isinstance(event, p.Problem):
            if event.kind != 'race_mode': slot.safety_ok = False
            slot.ut_disabled = event.kind == 'disabled'
            if event.kind == 'invalid_slot':
                self._skipped.add(name)
                if not self._admin_explicit and self.admin_slot in self._skipped:
                    self.admin_slot = next((n for n in sorted(self.slots) if n not in self._skipped), self.admin_slot)
                    self.admin_session.invalidate()
            self.log(f'{name}: {event.message}')
        elif isinstance(event, p.PasswordRequired):
            self.fail('The room requires a connection password; the admin password is not a room password.')

    def server_output(self, name, text, args):
        if name != self.admin_slot: return
        client = self.slots[name].client
        kind = args.get('type')
        if kind == 'Join' and args.get('team') == client.team:
            self.presence.on_join(args['slot'], args.get('tags', []))
        elif kind == 'Part' and args.get('team') == client.team: self.presence.on_part(args['slot'])
        # Everything else this connection hears also reaches the host's own session.
        own_admin_echo = (kind == 'Chat' and args.get('slot') == client.slot and args.get('team') == client.team
                          and str(args.get('message', '')).startswith('!admin'))
        if kind == 'AdminCommandResult':
            self.admin_session.on_output(text)
            self._admin_lines += 1
            self.emit(p.BotAdminOutput(text))
        elif kind == 'CommandResult' or own_admin_echo:
            # Login replies and the masked command echo. The server also broadcasts some
            # CommandResults, such as !players, so these stay out of the shared Console.
            self.admin_session.on_output(text)
            self.emit(p.BotLog(text))

    async def _send_admin(self, text):
        slot = self.slots.get(self.admin_slot)
        if not slot or not slot.connected or not slot.client.server:
            raise ConnectionError('Admin slot is disconnected')
        guard = _grant_context.get()
        if guard is not None and text.startswith('!admin /hint '):
            target, epoch, items, missing, force = guard
            client = target.client
            if (client._epoch != epoch or tuple(client.items_received) != items or
                    frozenset(client.missing_locations) != missing or not self._observation(target, force).eligible):
                raise ConnectionError('Grant cancelled because eligibility or logic inputs changed')
        await slot.client.send_msgs([{'cmd': 'Say', 'text': text}])

    async def admin(self, command):
        if self.failed: return AdminResult(False, 'Bot is disabled')
        heard = self._admin_lines
        try:
            result = await self.admin_session.run(command)
        except AdminAuthError as error:
            self.fail(error); return AdminResult(False, 'Admin authentication failed; no grants will be attempted.')
        except Exception:
            result = AdminResult(False, 'Admin connection unavailable')
        # Lines the server sent were emitted as they arrived, so only a silent failure needs reporting.
        if not result.ok and heard == self._admin_lines: self.emit(p.BotAdminOutput(result.message))
        return result

    async def _update_all(self):
        for slot in list(self.slots.values()): await slot.client.update()

    def _view(self, slot, force=False):
        client, record = slot.client, slot.record
        race = any(s.client.stored_data.get('_read_race_mode') for s in self.slots.values())
        status_key = f'_read_client_status_{client.team}_{client.slot}'
        ready = (slot.connected and slot.snapshot is not None and client._loaded and client._race_known
                 and status_key in client.stored_data and client.hint_key in client.stored_data and not self.failed)
        return SlotView(record.opted_out, record.paused, slot.ut_disabled, bool(race),
                        client.stored_data.get(status_key, 30) == 30,
                        bool(slot.snapshot and slot.snapshot.go_mode == 'yes'),
                        bool(ready and slot.safety_ok), force or self.presence.is_present(client.slot))

    def _observation(self, slot, force=False):
        return Observation(slot.snapshot.counts['stuck'] if slot.snapshot else 0,
                           len(slot.client.checked_locations), is_eligible(self._view(slot, force)), time.time())

    def _save(self, slot):
        if self.store and self.store._lock is not None and slot.number is not None:
            self.store.save(slot.team, slot.number, slot.record)

    async def _ticks(self):
        try:
            while self.running and not self.failed:
                for slot in list(self.slots.values()):
                    obs = self._observation(slot)
                    if slot.record.state == BkState.grant and slot.name not in self._grants and slot.connected:
                        hints = slot.client.stored_data.get(slot.client.hint_key)
                        if hints is not None:
                            if any(h['item'] == slot.record.pending_item and h['receiving_player'] == slot.client.slot
                                   for h in hints):
                                confirm_grant(slot.record, obs); self.log(f'{slot.name}: pending hint confirmed after restart')
                            else: fail_grant(slot.record, obs, self.settings)
                    if step(slot.record, obs, self.settings): self._schedule(slot, False)
                    self._save(slot)
                    await self._publish(slot, obs)
                self.emit(p.BotSlots(self.rows()))
                await asyncio.sleep(self.settings.tick_seconds)
        except asyncio.CancelledError: raise
        except Exception as error: self.fail(error)

    def _schedule(self, slot, force):
        if slot.name in self._grants: return self._grants[slot.name]
        task = asyncio.create_task(self._grant(slot, force), name='BK grant')
        self._grants[slot.name] = task
        def done(finished):
            self._grants.pop(slot.name, None)
            if not finished.cancelled() and finished.exception(): self.fail(finished.exception())
        task.add_done_callback(done); return task

    async def grant_now(self, name):
        slot = self.slots[name]
        if self._observation(slot, True).eligible and force_grant(slot.record, self.settings):
            self._save(slot); await self._schedule(slot, True)
        else: self.log(f'{name}: grant now blocked by safety, policy cap, or an active grant.')

    async def _grant(self, slot, force):
        client, record = slot.client, slot.record
        try:
            await client.update()
            obs = self._observation(slot, force)
            if not obs.eligible or (not force and obs.count > self.settings.threshold):
                # The player moved on or left. That's not a failed hint, so there's no retry penalty.
                record.state = BkState.stuck; return
            old_hints = list(client.stored_data.get(client.hint_key) or [])
            open_items = {h['item'] for h in old_hints if h['receiving_player'] == client.slot and not h['found']}
            items = [ReceivedItem(*item) for item in client.items_received]
            epoch = client._epoch; missing = set(client.missing_locations)
            candidates = await self.logic.run(rank, self.engine, slot.name, items, missing,
                                              open_items, count_excluded=self.settings.count_excluded)
            if (epoch != client._epoch or items != [ReceivedItem(*i) for i in client.items_received]
                    or missing != client.missing_locations):
                record.state = BkState.stuck; return  # retry fresh data, without spending or a failed-attempt penalty
            for candidate in candidates[:self.settings.max_candidate_attempts]:
                obs = self._observation(slot, force)
                if (not obs.eligible or client._epoch != epoch or missing != client.missing_locations
                        or items != [ReceivedItem(*i) for i in client.items_received]): break
                record.pending_item = candidate.item_id
                record.retry_after = time.time() + self.settings.cooldown_minutes * 60
                self._save(slot)  # durable intent before the network side effect
                token = _grant_context.set((slot, epoch, tuple(client.items_received),
                                            frozenset(client.missing_locations), force))
                try: result = await self.admin(hint_command(slot.name, candidate.item_id))
                finally: _grant_context.reset(token)
                if self.failed: break
                deadline = asyncio.get_running_loop().time() + self.settings.hint_confirm_seconds
                while slot.connected and client._epoch == epoch:
                    hints = client.stored_data.get(client.hint_key) or []
                    if any(h not in old_hints and h['item'] == candidate.item_id and
                           h['receiving_player'] == client.slot for h in hints):
                        confirm_grant(record, self._observation(slot, force)); self._save(slot)
                        self.log(f'{slot.name}: hint granted — {candidate.reason()}'); return
                    if not result.ok or asyncio.get_running_loop().time() >= deadline: break
                    await asyncio.sleep(0.05)
                if not slot.connected or client._epoch != epoch: return  # reconcile durable intent on reconnect
            fail_grant(record, self._observation(slot, force), self.settings)
            self.log(f'{slot.name}: no hint delivered ({len(candidates)} candidates); will retry after the cooldown.')
        finally: self._save(slot)

    async def _publish(self, slot, obs):
        if not slot.connected or not self.store or self.failed: return
        r = slot.record
        next_at = None
        if r.state == BkState.cooldown: next_at = r.last_grant_at + self.settings.cooldown_minutes * 60
        elif r.state == BkState.stuck and obs.eligible:
            next_at = max(r.retry_after, int(obs.now + max(0, self.settings.stuck_minutes * 60 - r.stuck_seconds)))
        value = {'state': r.state.value, 'hints_used': r.hints_used,
                 'cap': self.settings.max_hints_per_slot, 'next_eligible_at': next_at}
        # Set causes a server save. Publish only real status changes, never a
        # heartbeat that could artificially keep a sleeping room alive.
        if self._published.get(slot.name) == value: return
        await slot.client.send_msgs([{'cmd': 'Set', 'key': slot.client.bk_key, 'default': None, 'want_reply': False,
                                      'operations': [{'operation': 'replace', 'value': value}]}])
        self._published[slot.name] = value

    def rows(self):
        return [dict(name=slot.name, count=slot.snapshot.counts['stuck'] if slot.snapshot else None,
                     state=slot.record.state.value, stuck_seconds=slot.record.stuck_seconds,
                     hints_used=slot.record.hints_used, cap=self.settings.max_hints_per_slot,
                     next_eligible_at=self._published.get(slot.name, {}).get('next_eligible_at'),
                     presence='connected' if self.presence.is_present(slot.client.slot) else 'not seen',
                     connected=slot.connected, paused=slot.record.paused, opted_out=slot.record.opted_out)
                for slot in self.slots.values()]

    def set_paused(self, name, value):
        slot = self.slots[name]; slot.record.paused = value; slot.record.was_eligible = False; self._save(slot)
        self.emit(p.BotSlots(self.rows()))
    def set_opted_out(self, name, value):
        slot = self.slots[name]; slot.record.opted_out = value; slot.record.was_eligible = False; self._save(slot)
        self.emit(p.BotSlots(self.rows()))
    def reset_cooldown(self, name):
        slot = self.slots[name]; reset_cooldown(slot.record, self._observation(slot)); self._save(slot)
        self.emit(p.BotSlots(self.rows()))

    async def stop(self):
        if self._stopping: return
        self._stopping = True; self.running = False
        if self._start_task and self._start_task is not asyncio.current_task() and not self._start_task.done():
            self._start_task.cancel(); await asyncio.gather(self._start_task, return_exceptions=True)
        if self._tick_task:
            self._tick_task.cancel(); await asyncio.gather(self._tick_task, return_exceptions=True)
        tasks = list(self._grants.values())
        for task in tasks: task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        for slot in self.slots.values():
            self._save(slot); await slot.client.shutdown()
        await self.logic.close()
        if self.store: self.store.release()
        self.emit(p.BotStatus(False, 'Bot stopped')); self.finished.set()
