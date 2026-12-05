import json
from datetime import UTC, datetime
from email.message import Message
from urllib.error import HTTPError

import pytest

from multiverse_tracker.engine.snapshot import ReceivedItem
from multiverse_tracker.webhost import RoomRef, WebHostError, fetch_progress, fetch_totals, parse_room_url, resolve_room


@pytest.mark.parametrize(
    "url, expected",
    [
        ("https://archipelago.gg/room/AbC-_1", RoomRef("https://archipelago.gg", "AbC-_1")),
        (" https://archipelago.gg/room/x/ ", RoomRef("https://archipelago.gg", "x")),
        ("archipelago.gg:38281", None),
        ("https://archipelago.gg/tracker/x", None),
        ("", None),
    ],
)
def test_parse_room_url(url, expected):
    assert parse_room_url(url) == expected


def test_resolve_waits_for_port():
    calls, sleeps = [], []
    ports = iter([0, 0, 38281])

    def get(url):
        calls.append(url)
        return (
            b"room page"
            if "/api/" not in url
            else json.dumps({"last_port": next(ports), "tracker": "t", "players": [["Alice", "Game"]]}).encode()
        )

    room = resolve_room(RoomRef("https://archipelago.gg", "x"), get=get, sleep=sleeps.append)
    assert room.address == "archipelago.gg:38281"
    assert room.tracker == "t"
    assert sleeps == [1, 1]
    assert calls[0] == "https://archipelago.gg/room/x"


def test_resolve_gives_up():
    with pytest.raises(WebHostError, match="didn't start"):
        resolve_room(RoomRef("https://archipelago.gg", "x"), get=lambda _: b'{"last_port": 0}', sleep=lambda _: None, attempts=3)


def test_resolve_404():
    def get(url):
        raise HTTPError(url, 404, "missing", Message(), None)

    with pytest.raises(WebHostError, match="Room not found."):
        resolve_room(RoomRef("https://archipelago.gg", "x"), get=get)


def test_fetch_progress_parses():
    raw = {
        "player_items_received": [
            {"team": 0, "player": 1, "items": [[1001, 5, 2, 1]]},
            {"team": 0, "player": 2, "items": []},
            {"team": 1, "player": 3, "items": []},
        ],
        "player_checks_done": [{"team": 0, "player": 1, "locations": [5, 6]}, {"team": 0, "player": 2, "locations": []}],
        "activity_timers": [
            {"team": 0, "player": 1, "time": "Sat, 07 Nov 2026 12:00:00 GMT"},
            {"team": 0, "player": 2, "time": None},
        ],
    }
    urls = []

    def get(url):
        urls.append(url)
        return json.dumps(raw).encode()

    progress = fetch_progress("https://host", "t", 0, get=get)
    assert set(progress) == {1, 2}
    assert progress[1].checked == frozenset({5, 6})
    assert progress[1].received == [ReceivedItem(1001, 5, 2, 1)]
    assert progress[1].last_check == datetime(2026, 11, 7, 12, tzinfo=UTC)
    assert progress[2].last_check is None
    assert urls == ["https://host/api/tracker/t"]
    assert set(fetch_progress("https://host", "t", 1, get=get)) == {3}  # Another team's slot numbers.


def test_fetch_totals():
    raw = {
        "player_locations_total": [
            {"team": 0, "player": 1, "total_locations": 11},
            {"team": 1, "player": 2, "total_locations": 22},
        ]
    }
    assert fetch_totals("https://host", "t", 0, get=lambda _: json.dumps(raw).encode()) == {1: 11}
    assert fetch_totals("https://host", "t", 1, get=lambda _: json.dumps(raw).encode()) == {2: 22}


def test_malformed_progress_is_readable():
    with pytest.raises(WebHostError, match="Invalid tracker response"):
        fetch_progress("https://host", "t", 0, get=lambda _: b'{"player_items_received": [null]}')
