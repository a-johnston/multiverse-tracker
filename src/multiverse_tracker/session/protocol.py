"""JSON-line IPC. This module imports neither Archipelago nor Qt.

Each line has a `type` discriminator and the message's dataclass fields. Lines
are UTF-8 JSON without a trailing newline; the transport supplies the newline.
"""

from __future__ import annotations

import json
import os
import sys
import types
from dataclasses import asdict, dataclass, field
from functools import cache
from io import TextIOWrapper
from typing import Any, ClassVar, Literal, TextIO, get_args, get_origin, get_type_hints


class ProtocolError(ValueError):
    """An invalid or unsupported IPC message."""


@cache
def _field_types(message_type: type[Message]) -> dict[str, Any]:
    return get_type_hints(message_type)


def _valid(value: object, annotation: Any) -> bool:
    origin = get_origin(annotation)
    args = get_args(annotation)
    if origin is types.UnionType:
        return any(_valid(value, option) for option in args)
    if origin is Literal:
        return value in args
    if origin is list:
        return isinstance(value, list) and (not args or all(_valid(v, args[0]) for v in value))
    if origin is dict:
        return isinstance(value, dict) and (not args or all(_valid(k, args[0]) and _valid(v, args[1]) for k, v in value.items()))
    return type(value) is annotation


@dataclass(frozen=True)
class Message:
    _types: ClassVar[dict[str, type[Message]]] = {}

    def __init_subclass__(cls) -> None:
        super().__init_subclass__()
        Message._types[cls.__name__] = cls

    def to_json(self) -> str:
        return json.dumps(
            {"type": type(self).__name__, **asdict(self)},
            ensure_ascii=False,
            separators=(",", ":"),
        )

    @classmethod
    def from_json(cls, line: str | bytes) -> Message:
        try:
            data = json.loads(line)
            if not isinstance(data, dict):
                raise TypeError
            kind = data.pop("type")
            message_type = cls._types[kind]
            if cls is not Message and message_type is not cls:
                raise ValueError
            hints = _field_types(message_type)
            if any(key not in hints or not _valid(value, hints[key]) for key, value in data.items()):
                raise ValueError
            return message_type(**data)
        except (ValueError, TypeError, KeyError) as exc:
            # Never include the raw line: Connect/Input carry secrets.
            raise ProtocolError("Invalid session message") from exc


@dataclass(frozen=True)
class Connect(Message):
    address: str
    name: str
    password: str = field(repr=False)


@dataclass(frozen=True)
class Disconnect(Message):
    pass


@dataclass(frozen=True)
class Input(Message):
    text: str = field(repr=False)  # can contain !admin login


@dataclass(frozen=True)
class SetHintStatus(Message):
    player: int
    location: int
    status: int


@dataclass(frozen=True)
class Ignore(Message):
    location_id: int


@dataclass(frozen=True)
class Shutdown(Message):
    pass


@dataclass(frozen=True)
class Status(Message):
    state: Literal["disconnected", "connecting", "connected", "error"]
    message: str


@dataclass(frozen=True)
class RuntimeInfo(Message):
    archipelago_version: str


@dataclass(frozen=True)
class Connected(Message):
    address: str
    name: str
    game: str
    slot: int
    team: int
    seed: str
    server_version: str = ""
    generator_version: str = ""


@dataclass(frozen=True)
class SnapshotMsg(Message):
    entries: list[dict]
    counts: dict[str, int]
    go_mode: str
    confidence: Literal["unvalidated", "unavailable"] = "unvalidated"
    out_of_logic: list[dict] = field(default_factory=list)


@dataclass(frozen=True)
class Hints(Message):
    rows: list[dict]


@dataclass(frozen=True)
class Printed(Message):
    parts: list[dict]
    kind: str


@dataclass(frozen=True)
class Names(Message):
    items: list[str]
    item_groups: list[str]
    locations: list[str]
    commands: list[str]


@dataclass(frozen=True)
class Problem(Message):
    kind: str
    message: str


@dataclass(frozen=True)
class Players(Message):
    rows: list[dict]
    status: str
    yaml_names: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class AdminState(Message):
    admin: bool


@dataclass(frozen=True)
class HintNextBest(Message):
    slot: str


@dataclass(frozen=True)
class AssignYaml(Message):
    slot: str
    yaml_name: str


@dataclass(frozen=True)
class RequestSlotData(Message):
    request: int
    slot: int


@dataclass(frozen=True)
class SlotData(Message):
    request: int
    values: dict = field(default_factory=dict)
    message: str = ""


@dataclass(frozen=True)
class PreviewSlotData(Message):
    request: int
    slot: int
    overrides: dict = field(repr=False)


@dataclass(frozen=True)
class SlotDataPreview(Message):
    request: int
    counts: dict[str, int] = field(default_factory=dict)
    message: str = ""


@dataclass(frozen=True)
class SetPlayersEnabled(Message):
    enabled: bool


@dataclass(frozen=True)
class UnapprovedVersion(Message):
    version: str
    sha256: str


def open_pipe() -> tuple[TextIO, TextIO]:
    """Preserve stdout for IPC, redirect Python *and native* world output to stderr.

    Must be called before any Archipelago import (including bootstrap activation).
    Call only once, in the session process, never in the UI or a test runner.
    """
    sys.stdout.flush()
    if not isinstance(sys.stdin, TextIOWrapper):
        raise TypeError("Session input must be a text stream with a configurable encoding")
    sys.stdin.reconfigure(encoding="utf-8")
    writer = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    return sys.stdin, writer
