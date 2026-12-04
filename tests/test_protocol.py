import os
import subprocess
import sys

import pytest

from multiverse_tracker.session import protocol as p

MESSAGES = [
    p.Connect("localhost:1234", "Zoë 🐸", "secret"),
    p.Disconnect(),
    p.Input("!players"),
    p.SetHintStatus(2, 123, 30),
    p.Ignore(123),
    p.Shutdown(),
    p.Status("connected", "Ready"),
    p.RuntimeInfo("0.6.7"),
    p.Connected("localhost:1234", "Alice", "Game", 1, 0, "seed", "0.6.8", "0.6.7"),
    p.SnapshotMsg(
        [{"id": 1, "name": "Hi", "region": "R", "group": "default"}],
        {"in_logic": 1},
        "no",
        out_of_logic=[{"id": 2, "name": "Far Away", "region": "R", "group": "out_of_logic"}],
    ),
    p.Hints([{"location": 123}]),
    p.RequestSlotData(5, 2),
    p.SlotData(5, {"no_logic": 1, "tricks": ["one", "two"], "other": None}),
    p.PreviewSlotData(6, 2, {"no_logic": 0, "tricks": []}),
    p.SlotDataPreview(6, {"in_logic": 3, "glitched": 0, "excluded": 2}, "Unvalidated"),
    p.Printed([{"text": "<b>x</b>", "color": "plum"}], "chat"),
    p.Names(["Lamp"], ["Keys"], ["Tower"], ["!hint", "/help"]),
    p.Problem("no_yaml", "Missing YAML"),
]


@pytest.mark.parametrize("message", MESSAGES)
@pytest.mark.parametrize("as_bytes", [False, True], ids=["text", "utf8_bytes"])
def test_message_round_trip(message, as_bytes):
    line = message.to_json()
    assert "\n" not in line
    payload = line.encode("utf-8") if as_bytes else line
    assert p.Message.from_json(payload) == message
    assert type(message).from_json(payload) == message


@pytest.mark.parametrize(
    "line",
    [
        "[]",
        "{}",
        '{"type":"unknown"}',
        '{"type":"Input"}',
        '{"type":"Shutdown","extra":1}',
        "not json",
        '{"type":"Input","text":null}',
        '{"type":"Ignore","location_id":true}',
        '{"type":"Status","state":"oops","message":"bad"}',
    ],
)
def test_invalid_message_is_friendly(line):
    with pytest.raises(p.ProtocolError):
        p.Message.from_json(line)


def test_passwords_not_in_repr():
    assert "secret" not in repr(p.Connect("host:1234", "Alice", "secret"))


def test_world_print_and_fd_write_cannot_corrupt_pipe():
    code = """
import os
from multiverse_tracker.session.protocol import open_pipe, Status
reader, writer = open_pipe()
print("world print", flush=True)
os.write(1, b"native world print\\n")
writer.write(Status("connected", "Ready").to_json() + "\\n")
writer.flush()
"""
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert p.Message.from_json(result.stdout.strip()) == p.Status("connected", "Ready")
    assert "world print" in result.stderr and "native world print" in result.stderr


def test_pipe_reads_utf8_independently_of_process_locale():
    code = """
from multiverse_tracker.session.protocol import open_pipe, Message
reader, writer = open_pipe()
writer.write(Message.from_json(reader.readline()).to_json() + "\\n")
writer.flush()
"""
    message = p.Connect("localhost:1234", "Zoë 🐸", "")
    result = subprocess.run(
        [sys.executable, "-c", code],
        input=(message.to_json() + "\n").encode(),
        capture_output=True,
        env={**os.environ, "PYTHONIOENCODING": "ascii"},
        check=True,
    )
    assert p.Message.from_json(result.stdout) == message


def test_protocol_imports_without_archipelago_or_qt():
    subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; import multiverse_tracker.session.protocol; "
                "assert 'BaseClasses' not in sys.modules; assert 'PySide6' not in sys.modules"
            ),
        ],
        check=True,
    )
