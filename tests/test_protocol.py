import os
import subprocess
import sys

import pytest

from multiverse_tracker.session import protocol as p


@pytest.mark.parametrize(
    "message",
    [
        p.Shutdown(),
        p.Status("connected", "Ready"),
        p.Input("line one\nline two"),
        p.Players([{"name": "Bob", "state": "No YAML"}], ["Alice"]),
        p.SlotData(5, {"no_logic": 1, "tricks": ["one", "two"], "other": None}),
        p.SnapshotMsg(
            [{"id": 1, "name": "Hi", "region": "R", "group": "default"}],
            {"in_logic": 1},
            "no",
            out_of_logic=[{"id": 2, "name": "Far Away", "region": "R", "group": "out_of_logic"}],
        ),
    ],
)
def test_message_round_trip(message):
    line = message.to_json()
    assert "\n" not in line
    assert p.Message.from_json(line) == message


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
