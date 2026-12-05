"""Typo-tolerant fuzzy matching over whitespace-separated tokens. Pure Python, no Qt or Archipelago imports.

Each query token is matched greedily, fzf style, from every place in the text it could start: each of its
characters takes its next occurrence. When a character breaks a run, a one-character lookahead treats it as
a wrong, swapped or extra letter and skips it, rather than jumping ahead to a later word. A token may skip
about a quarter of its characters. Matched characters score, word boundaries and consecutive runs earn
bonuses, gaps and skips cost. Tokens are placed longest first, in any order, and each claims the range of
text it spans so later tokens cannot reuse it. A token that cannot be placed well is dropped. The text
matches when the placed tokens reach a share of the score the query would get against itself.
"""

from __future__ import annotations

import heapq
import itertools
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

# Alignment scores.
SCORE_MATCH = 16
GAP_START = -3
GAP_EXTEND = -1
BONUS_START = 16  # query character matches the very first character of the text
BONUS_BOUNDARY = 8  # match follows a non-alphanumeric character or a lower-to-upper transition
BONUS_CONSECUTIVE = 5  # match directly follows the previous matched character

# Typos and tokens.
PENALTY_SKIP = -8  # a query character with no counterpart in the text
CHARS_PER_SKIP = 4  # a token may skip ceil(len / CHARS_PER_SKIP) of its characters
BONUS_IN_ORDER = 1  # two or more tokens were found in the order they were typed

# Filtering, as fractions of the score a token or query gets when matched against itself.
MIN_TOKEN_FRACTION = 0.5  # weaker placements are dropped so they don't block a later token
MIN_SCORE_PERCENT = 25
MAX_SCORE_PERCENT = 100
DEFAULT_SCORE_PERCENT = 50  # the cutoff, relative to how the query scores against itself


@dataclass(frozen=True, slots=True)
class Match:
    """A candidate and how it matched.

    `positions` are the text indices whose character was matched. Skipped query characters claim no
    position, so highlighting never marks a character the query didn't use.
    """

    text: str
    score: int
    positions: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class SearchOptions:
    fuzzy: bool = True
    min_score: int = DEFAULT_SCORE_PERCENT
    require_all_terms: bool = False

    def matcher(self, terms: Iterable[str]) -> Matcher | LiteralMatcher:
        if self.fuzzy:
            return Matcher(" ".join(terms), min_score=self.min_score, require_all_terms=self.require_all_terms)
        return LiteralMatcher(terms)


DEFAULT_SEARCH = SearchOptions()


def _lower(text: str) -> str:
    lowered = text.lower()
    if len(lowered) == len(text):
        return lowered
    # A few characters lowercase to several (İ -> an i and a combining dot). Keep one character per
    # source character so positions stay usable into the original text; such a character keeps its
    # original form, so typing its lowercase spelling does not reach it.
    return "".join(low if len(low := char.lower()) == 1 else char for char in text)


def _bonus(text: str, i: int) -> int:
    if i == 0:
        return BONUS_START
    previous, char = text[i - 1], text[i]
    return BONUS_BOUNDARY if not previous.isalnum() or (previous.islower() and char.isupper()) else 0


def _placement_score(text: str, positions: Sequence[int], skipped: int) -> int:
    score = skipped * PENALTY_SKIP + sum(SCORE_MATCH + _bonus(text, position) for position in positions)
    for previous, position in itertools.pairwise(positions):
        gap = position - previous - 1
        score += BONUS_CONSECUTIVE if gap == 0 else GAP_START + (gap - 1) * GAP_EXTEND
    return score


@dataclass(frozen=True, slots=True)
class _Token:
    index: int  # position in the query
    chars: str
    skips: int  # how many of its characters may go unmatched
    ideal: int  # score against itself
    ceiling: int  # no placement scores above this

    @classmethod
    def of(cls, index: int, chars: str) -> _Token:
        n = len(chars)
        ceiling = n * SCORE_MATCH + BONUS_START + (n - 1) * (BONUS_CONSECUTIVE + BONUS_BOUNDARY)
        return cls(index, chars, -(-n // CHARS_PER_SKIP), _placement_score(chars, range(n), 0), ceiling)

    def scan(self, lowered: str, start: int, hi: int) -> tuple[list[int], int] | None:
        """Greedily match from `start` within lowered[:hi]: the matched positions and how many characters were skipped."""
        chars, positions, skipped = self.chars, [], 0
        pos, i = start, 0
        while i < len(chars):
            following = chars[i + 1] if i + 1 < len(chars) else None
            if positions and following and skipped < self.skips and pos < hi and lowered[pos] != chars[i]:
                if lowered[pos] == following:  # An extra or swapped letter: drop it and continue the run.
                    skipped, i = skipped + 1, i + 1
                    continue
                if pos + 1 < hi and lowered[pos + 1] == following:  # A wrong letter: step over it in both.
                    skipped, i, pos = skipped + 1, i + 1, pos + 1
                    continue
            found = lowered.find(chars[i], pos, hi)
            if found < 0:
                skipped += 1
                if skipped > self.skips:
                    return None
            else:
                positions.append(found)
                pos = found + 1
            i += 1
        return (positions, skipped) if positions else None

    def place(self, text: str, lowered: str, lo: int, hi: int) -> tuple[int, list[int]] | None:
        """The best greedy match starting anywhere in [lo, hi), if it scores at least MIN_TOKEN_FRACTION of ideal."""
        best: tuple[int, list[int]] | None = None
        while lo < hi and (scanned := self.scan(lowered, lo, hi)) is not None:
            positions, skipped = scanned
            score = _placement_score(text, positions, skipped)
            if best is None or score > best[0]:
                best = (score, positions)
            lo = positions[0] + 1
        return best if best is not None and best[0] >= MIN_TOKEN_FRACTION * self.ideal else None


@dataclass(frozen=True, slots=True)
class _Query:
    tokens: tuple[_Token, ...]  # longest first, so short tokens can't take the room a long one needs
    cutoff: float
    require_all_terms: bool

    @classmethod
    def of(cls, query: str, min_score: int, require_all_terms: bool) -> _Query:
        tokens = sorted(itertools.starmap(_Token.of, enumerate(_lower(query).split())), key=lambda t: (-len(t.chars), t.index))
        return cls(tuple(tokens), min_score * sum(t.ideal for t in tokens) / 100, require_all_terms)

    def score(self, text: str) -> tuple[int, tuple[int, ...]] | None:
        """Place every token it can and total the score, or None when the text falls short of the cutoff."""
        lowered = _lower(text)
        free = [(0, len(lowered))]
        total, remaining = 0, sum(token.ceiling for token in self.tokens)
        starts: list[tuple[int, int]] = []  # (query index, first matched position)
        matched: list[int] = []
        for token in self.tokens:
            remaining -= token.ceiling
            placements = ((placed, i) for i, (lo, hi) in enumerate(free) if (placed := token.place(text, lowered, lo, hi)))
            best = max(placements, key=lambda pair: pair[0][0], default=None)
            if best is None:
                if self.require_all_terms:
                    return None
            else:
                (score, spots), i = best
                lo, hi = free[i]
                free[i : i + 1] = [r for r in ((lo, spots[0]), (spots[-1] + 1, hi)) if r[0] < r[1]]
                total += score
                starts.append((token.index, spots[0]))
                matched.extend(spots)
            if total + remaining < self.cutoff:
                return None
        if len(starts) > 1 and all(a[1] < b[1] for a, b in itertools.pairwise(sorted(starts))):
            total += BONUS_IN_ORDER
        return (total, tuple(sorted(matched))) if total >= self.cutoff else None


class Matcher:
    """A query prepared once, for testing many texts one at a time: a filter rather than a ranking."""

    __slots__ = ("_query",)

    def __init__(self, query: str, *, min_score: int = DEFAULT_SCORE_PERCENT, require_all_terms: bool = False) -> None:
        self._query = _Query.of(query, min_score, require_all_terms)

    def __bool__(self) -> bool:
        """Whether the query has any tokens; an empty or blank query keeps every text."""
        return bool(self._query.tokens)

    def test(self, text: str) -> Match | None:
        """How `text` matches, or None when it does not. Every text matches an empty query."""
        if not self._query.tokens:
            return Match(text, 0, ())
        result = self._query.score(text)
        return None if result is None else Match(text, *result)


class LiteralMatcher:
    """Every term must be a case-insensitive substring; a quoted phrase can be passed as one term."""

    def __init__(self, terms: Iterable[str]) -> None:
        self.terms = tuple(_lower(term.strip()) for term in terms if term.strip())

    def __bool__(self) -> bool:
        return bool(self.terms)

    def test(self, text: str) -> Match | None:
        if not self.terms:
            return Match(text, 0, ())
        lowered = _lower(text)
        score = 0
        positions: set[int] = set()
        for term in self.terms:
            start = lowered.find(term)
            if start == -1:
                return None
            score += SCORE_MATCH * len(term)
            if start == 0:
                score += BONUS_START
            elif not text[start - 1].isalnum():
                score += BONUS_BOUNDARY
            positions.update(range(start, start + len(term)))
        return Match(text, score, tuple(sorted(positions)))


def match(query: str, candidates: Iterable[str], limit: int = 50, *, options: SearchOptions = DEFAULT_SEARCH) -> list[Match]:
    """Match query against candidates, best first: higher score, then shorter text, then alphabetical."""
    matcher = options.matcher(query.split())
    if not matcher:
        ordered = heapq.nsmallest(limit, candidates, key=lambda t: (t.casefold(), t))
        return [Match(t, 0, ()) for t in ordered]
    hits = (hit for text in candidates if (hit := matcher.test(text)) is not None)
    return heapq.nsmallest(limit, hits, key=lambda hit: (-hit.score, len(hit.text), hit.text.casefold(), hit.text))
