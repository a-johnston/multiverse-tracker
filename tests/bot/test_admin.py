import asyncio
import shlex

import pytest

from multiverse_tracker.bot.admin import AdminAuthError, AdminSession, hint_command
from multiverse_tracker.bot.presence import PresenceTracker


@pytest.mark.parametrize("name", ["Riley", "Riley Smith", "O'Neil", "Zoë 🐸"])
def test_hint_quoting(name):
    assert shlex.split(hint_command(name, 123).removeprefix("!admin ")) == [
        "/hint",
        name,
        "123",
    ]


def test_presence_nonbot_counts_checks_and_reset():
    p = PresenceTracker("MVTBot")
    p.on_join(1, ["MVTBot"])
    assert not p.is_present(1)
    p.on_join(1, ["AP"])
    assert p.is_present(1)
    p.on_part(1)
    p.on_part(1)
    assert not p.is_present(1)
    p.on_check(1)
    assert p.is_present(1)
    p.reset()
    assert not p.is_present(1)


async def test_login_reuse_rejection_and_serialization():
    sent = []
    reject = False

    async def send(command):
        nonlocal reject
        sent.append(command)
        if command.startswith("!admin login"):
            admin.on_output("Login successful.")
        elif reject:
            reject = False
            admin.on_output("You must first login using !admin login [password]")
        else:
            admin.on_output("Players: Alice")

    admin = AdminSession(send, "secret", reply_seconds=0.01)
    assert (await admin.run("/players")).ok
    assert (await admin.run("/players")).ok
    assert len([s for s in sent if "login secret" in s]) == 1
    reject = True
    results = await asyncio.gather(admin.run("/players"), admin.run("/players"))
    assert all(r.ok for r in results)
    assert len([s for s in sent if "login secret" in s]) == 2


async def test_unanswered_login_holds_the_command_and_can_be_retried():
    sent = []
    answering = False

    async def send(command):
        sent.append(command)
        if answering:
            admin.on_output(
                "Login successful." if "login" in command else "Players: Alice"
            )

    admin = AdminSession(send, "secret", reply_seconds=0.01)
    result = await admin.run("/players")
    assert not result.ok and "secret" not in result.message
    assert sent == ["!admin login secret"]
    answering = True
    assert (await admin.run("/players")).ok
    assert sent[-1] == "!admin /players"


async def test_wrong_password_never_in_error():
    async def send(command):
        admin.on_output("Password incorrect.")

    admin = AdminSession(send, "do-not-log", reply_seconds=0.01)
    with pytest.raises(AdminAuthError) as error:
        await admin.run("/players")
    assert "do-not-log" not in str(error.value) and "do-not-log" not in repr(admin)
