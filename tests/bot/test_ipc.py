import asyncio
import os
import sys
from pathlib import Path

import pytest

from multiverse_tracker.ap.bootstrap import AP_DIRNAME, sync_worlds
from multiverse_tracker.paths import HOME_ENV
from multiverse_tracker.session import protocol as p


@pytest.mark.parametrize(
    "message",
    [
        p.BotStart("host:1234", "secret", "/players", "Alice", "room-secret"),
        p.BotStop(),
        p.BotAdmin("/players"),
        p.BotRunPass(["Alice"], False, 2, 10, True),
        p.BotCancelPass(),
        p.BotSetOptedOut("Bob", True),
        p.BotAcknowledgePending("Alice"),
        p.BotPassStatus(False, 2, 2, 1, 0, 1, "Pass complete"),
        p.BotStatus(True, "running"),
        p.BotSlots([]),
        p.BotLog("line"),
        p.BotAdminOutput("text"),
    ],
)
def test_bot_messages_roundtrip(message):
    assert p.Message.from_json(message.to_json()) == message
    assert "secret" not in repr(message)


@pytest.mark.integration
async def test_real_bot_process_ipc_start_pass_exclusion_stop(ap_home, local_server, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    (home / AP_DIRNAME).symlink_to(ap_home / AP_DIRNAME, target_is_directory=True)
    fixtures = Path(__file__).parents[1] / "fixtures"
    sync_worlds([fixtures / "worlds"], home)
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "multiverse_tracker.bot",
        "--ipc",
        env={**os.environ, HOME_ENV: str(home)},
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdin, stdout, stderr = process.stdin, process.stdout, process.stderr
    assert stdin is not None and stdout is not None and stderr is not None
    errors = []

    async def drain():
        while data := await stderr.read(65536):
            errors.append(data)

    stderr_task = asyncio.create_task(drain())
    messages = []

    async def send(message):
        stdin.write((message.to_json() + "\n").encode())
        await stdin.drain()

    async def expect(kind, predicate=lambda m: True):
        async def read():
            while True:
                line = await stdout.readline()
                assert line, b"".join(errors).decode(errors="replace")
                message = p.Message.from_json(line)
                messages.append(message)
                if isinstance(message, kind) and predicate(message):
                    return message

        return await asyncio.wait_for(read(), 20)

    try:
        await send(p.BotStart(local_server.address, "testpass", str(fixtures / "players")))
        await expect(
            p.BotSlots,
            lambda m: len(m.rows) == 2 and all(r["count"] is not None for r in m.rows),
        )
        await send(p.BotRunPass(["Alice"], only_stuck=False, allow_unvalidated=True))
        result = await expect(p.BotPassStatus, lambda m: not m.running)
        assert result.confirmed == 1
        await send(p.BotSetOptedOut("Alice", True))
        await expect(p.BotSlots, lambda m: any(r["name"] == "Alice" and r["opted_out"] for r in m.rows))
        await send(p.BotStop())
        await expect(p.BotStatus, lambda m: m.message == "Bot stopped")
        # The Bot tab's Stop then Start reuses this process, so a second run must work.
        await send(p.BotStart(local_server.address, "testpass", str(fixtures / "players")))
        await expect(p.BotStatus, lambda m: m.running and m.message == "Bot running")
        await send(p.BotStop())
        await expect(p.BotStatus, lambda m: m.message == "Bot stopped")
        await send(p.Shutdown())
        assert await asyncio.wait_for(process.wait(), 10) == 0
        assert "testpass" not in str(messages) + b"".join(errors).decode(errors="replace")
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
        await stderr_task
