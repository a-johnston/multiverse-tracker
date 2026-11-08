import json
from dataclasses import dataclass, field
from pathlib import Path

from multiverse_tracker.storage import atomic_json, read_json


@dataclass
class SeedData:
    ignored: set[int] = field(default_factory=set)
    manual: list[str] = field(default_factory=list)
    assignments: dict[str, str] = field(default_factory=dict)


class SeedStore:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)

    @staticmethod
    def key(seed: str, team: int, slot: int) -> str:
        return json.dumps([seed, team, slot], ensure_ascii=False)

    def load(self, seed: str, team: int, slot: int) -> SeedData:
        try:
            all_data = read_json(self.path, {})
            raw = all_data.get(self.key(seed, team, slot), {"ignored": [], "manual": []})
            ignored, manual = raw["ignored"], raw["manual"]
            assignments = all_data.get(json.dumps([seed, team]), {})
            if not isinstance(assignments, dict) or not all(
                isinstance(k, str) and isinstance(v, str) for k, v in assignments.items()
            ):
                assignments = {}
            if not (
                isinstance(ignored, list)
                and all(type(i) is int for i in ignored)
                and isinstance(manual, list)
                and all(isinstance(i, str) for i in manual)
            ):
                raise ValueError("Invalid seed data")
            return SeedData(set(ignored), manual, assignments)
        except (KeyError, TypeError, ValueError, AttributeError):
            return SeedData()

    def save(self, seed: str, team: int, slot: int, data: SeedData) -> None:
        raw = read_json(self.path, {})
        if not isinstance(raw, dict):
            raw = {}
        raw[self.key(seed, team, slot)] = {
            "ignored": sorted(data.ignored),
            "manual": list(data.manual),
        }
        raw[json.dumps([seed, team])] = dict(data.assignments)
        atomic_json(self.path, raw)
