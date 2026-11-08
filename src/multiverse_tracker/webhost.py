"""AP-free WebHost room resolution and cached tracker data (team zero)."""

import json
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

from multiverse_tracker.engine.snapshot import ReceivedItem

type Get = Callable[[str], bytes]


class WebHostError(Exception):
    pass


@dataclass(frozen=True)
class RoomRef:
    base: str
    room_id: str


@dataclass(frozen=True)
class Room:
    address: str
    tracker: str
    players: list[tuple[str, str]]


@dataclass(frozen=True)
class PlayerProgress:
    checked: frozenset[int]
    received: list[ReceivedItem]
    last_check: datetime | None


def parse_room_url(text: str) -> RoomRef | None:
    match = re.fullmatch(r"(https?://[^/\s]+)/room/([A-Za-z0-9_-]+)/?", text.strip())
    return RoomRef(match[1], match[2]) if match else None


def http_get(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "multiverse-tracker"})
    with urllib.request.urlopen(request, timeout=15) as response:
        return response.read()


def _error(error: Exception) -> WebHostError:
    if isinstance(error, urllib.error.HTTPError):
        return WebHostError(f"HTTP {error.code}")
    if isinstance(error, OSError):
        return WebHostError("Network error")
    return WebHostError("Invalid tracker response")


def resolve_room(ref: RoomRef, get: Get = http_get, sleep: Callable[[float], None] = time.sleep, attempts: int = 10) -> Room:
    try:
        get(f"{ref.base}/room/{ref.room_id}")  # Wakes a sleeping room.
        for attempt in range(attempts):
            raw = json.loads(get(f"{ref.base}/api/room_status/{ref.room_id}"))
            port = raw.get("last_port")
            if type(port) is int and 0 < port <= 65535:
                hostname = urlsplit(ref.base).hostname
                if not hostname:
                    raise ValueError("Missing hostname")
                if ":" in hostname:
                    hostname = f"[{hostname}]"
                return Room(f"{hostname}:{port}", raw["tracker"], [tuple(player) for player in raw["players"]])
            if attempt < attempts - 1:
                sleep(1)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise WebHostError("Room not found.") from e
        raise _error(e) from e
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise _error(e) from e
    raise WebHostError("The room didn't start; try again in a minute.")


def fetch_progress(base: str, tracker: str, get: Get = http_get) -> dict[int, PlayerProgress]:
    try:
        raw = json.loads(get(f"{base}/api/tracker/{tracker}"))
        checked = {row["player"]: frozenset(row["locations"]) for row in raw["player_checks_done"] if row["team"] == 0}
        received = {
            row["player"]: [ReceivedItem(*item) for item in row["items"]]
            for row in raw["player_items_received"]
            if row["team"] == 0
        }
        timers = {
            row["player"]: parsedate_to_datetime(row["time"]) if row["time"] else None
            for row in raw["activity_timers"]
            if row["team"] == 0
        }
        return {
            slot: PlayerProgress(checked.get(slot, frozenset()), received.get(slot, []), timers.get(slot))
            for slot in checked.keys() | received.keys()
        }
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError) as e:
        raise _error(e) from e


def fetch_totals(base: str, tracker: str, get: Get = http_get) -> dict[int, int]:
    try:
        raw = json.loads(get(f"{base}/api/static_tracker/{tracker}"))
        return {row["player"]: row["total_locations"] for row in raw["player_locations_total"] if row["team"] == 0}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise _error(e) from e
