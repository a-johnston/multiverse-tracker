"""Shared matching for searchable tables, with optional field scopes."""

import re
from dataclasses import dataclass

from multiverse_tracker import fuzzy

# Accept an unfinished quote or field scope while the user is still typing.
_TERMS = re.compile(r'(\w+):(?:"([^"]*)"?|([^\s"]*))|("[^"]*"?|[^\s"]+)')


@dataclass(frozen=True, slots=True)
class SearchText:
    fields: tuple[str, ...]
    combined: str

    @classmethod
    def from_fields(cls, fields: tuple[str, ...]) -> "SearchText":
        return cls(fields, " ".join(fields))


@dataclass(frozen=True, slots=True)
class RowMatch:
    score: int
    positions: dict[int, tuple[int, ...]]


class TableFilter:
    def __init__(self, query: str, columns: dict[str, int], options: fuzzy.SearchOptions) -> None:
        free = []
        self.scoped: list[tuple[int, fuzzy.Matcher | fuzzy.LiteralMatcher]] = []
        for term in _TERMS.finditer(query):
            field, quoted, unquoted, plain = term.groups()
            column = columns.get(field.casefold()) if field else None
            if column is None:
                free.append(plain.strip('"') if plain else term[0])
            else:
                matcher = options.matcher([quoted or unquoted or ""])
                if matcher:
                    self.scoped.append((column, matcher))
        self.general = options.matcher(free)

    def __bool__(self) -> bool:
        return bool(self.scoped or self.general)

    def match(self, text: SearchText) -> RowMatch | None:
        score = 0
        positions: dict[int, set[int]] = {}
        for column, matcher in self.scoped:
            hit = matcher.test(text.fields[column])
            if hit is None:
                return None
            score += hit.score
            positions.setdefault(column, set()).update(hit.positions)
        if self.general:
            hit = self.general.test(text.combined)
            if hit is None:
                return None
            score += hit.score
            offset = 0
            for column, field in enumerate(text.fields):
                end = offset + len(field)
                matched = [p - offset for p in hit.positions if offset <= p < end]
                if matched:
                    positions.setdefault(column, set()).update(matched)
                offset = end + 1
        return RowMatch(score, {column: tuple(sorted(spots)) for column, spots in positions.items()})
