"""Runtime-boundary regressions, independent of the desktop widgets."""

import asyncio
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from multiverse_tracker.ap.runtime import RuntimeConfig
from multiverse_tracker.ap.stock import StockRuntime


@pytest.mark.parametrize("module", ["ap.runtime", "ap.stock", "ap.logic", "bot.runner"])
def test_runtime_contract_import_is_ap_and_qt_free(module):
    subprocess.run(
        [
            sys.executable,
            "-c",
            (
                f"import sys; import multiverse_tracker.{module}; "
                "assert 'BaseClasses' not in sys.modules; assert 'CommonClient' not in sys.modules; assert 'PySide6' not in sys.modules"
            ),
        ],
        check=True,
    )


@pytest.mark.parametrize(
    "args", [["-m", "multiverse_tracker.bot"], ["-c", "from multiverse_tracker.cli import main; main(['bot'])"]]
)
def test_removed_standalone_mode_has_actionable_error(args):
    result = subprocess.run([sys.executable, *args], capture_output=True, text=True, check=False)
    assert result.returncode == 2
    assert "Bot tab" in result.stderr
    assert "Traceback" not in result.stderr


def test_activation_disables_upstream_settings_autosave(activated):
    import settings

    assert settings.skip_autosave


async def test_stock_runtime_evaluates_only_dirty_slots(monkeypatch):
    runtime = StockRuntime(RuntimeConfig("host:1234", "pw", Path("/players")), lambda: None, lambda *args: None)
    alice, bob = SimpleNamespace(update=AsyncMock()), SimpleNamespace(update=AsyncMock())
    # Deliberately install protocol-like test doubles, not CommonContext clients.
    monkeypatch.setattr(runtime, "clients", {"Alice": alice, "Bob": bob})
    runtime.dirty.add("Bob")
    await runtime._update_dirty()
    assert not alice.update.called and bob.update.await_count == 1
    await runtime.worker.close()


async def test_guard_refuses_cancelled_hint_after_waiting_for_admin_lock(monkeypatch):
    from multiverse_tracker.ap.stock import _guard, _NotSent

    runtime = StockRuntime(RuntimeConfig("host:1234", "pw", Path("/players"), "Alice"), lambda: None, lambda *args: None)
    send = AsyncMock()
    monkeypatch.setattr(
        runtime, "clients", {"Alice": SimpleNamespace(server=True, view=SimpleNamespace(connected=True), send_msgs=send)}
    )
    monkeypatch.setattr(runtime, "usable", lambda *args: True)
    token = _guard.set(("Alice", 1, lambda: False))
    try:
        with pytest.raises(_NotSent):
            await runtime._send_admin("!admin /hint Alice 7")
        assert not send.called
    finally:
        _guard.reset(token)
        await runtime.worker.close()


@pytest.mark.integration
async def test_immediate_start_stop_does_not_hang(ap_home, local_server):
    from multiverse_tracker.bot.runner import BotRunner

    runner = BotRunner(local_server.address, "testpass", Path(__file__).parent / "fixtures" / "players")
    await runner.start()
    await asyncio.wait_for(runner.stop(), 5)
    assert not runner.running
