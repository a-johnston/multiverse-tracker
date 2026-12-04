"""Typo-tolerant fuzzy matching over whitespace-separated tokens. Pure Python, no Qt or Archipelago imports.

Each query token is aligned against the text on its own, fzf style: matched characters score, word
boundaries and consecutive runs earn bonuses, gaps cost. A token may also skip a few of its own
characters, which absorbs a wrong, swapped or extra letter. Tokens are placed longest first, in any
order, and each claims the range of text it spans so later tokens cannot reuse it. A token that cannot
be placed well is dropped. The text matches when the placed tokens reach a share of the score the
query would get against itself.
"""

from __future__ import annotations

import heapq
import itertools
from bisect import bisect_left
from collections import Counter, OrderedDict
from collections.abc import Iterable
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

_NEG = -(10**9)
UNMATCHED = -1  # the last matched position before anything has matched, and the start bonus state
NO_PREDECESSOR = -2  # a candidate position that no state can reach


@dataclass(frozen=True, slots=True)
class Match:
    """A candidate and how it matched.

    `positions` are the text indices whose character was matched. Characters dropped by the typo
    allowance claim no position, so highlighting them never marks a character the query didn't use.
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
    parts = []
    for char in text:
        low = char.lower()
        parts.append(low if len(low) == 1 else char)
    return "".join(parts)


def _bonus_string(text: str) -> str:
    """One digit per character: '2' start, '1' word boundary, '0' none."""
    if not text:
        return ""
    return "2" + "".join(
        "1" if not prev.isalnum() or (prev.islower() and ch.isupper()) else "0" for prev, ch in itertools.pairwise(text)
    )


_BONUS_BYTES = bytes.maketrans(b"012", bytes([0, BONUS_BOUNDARY, BONUS_START]))


@dataclass(frozen=True, slots=True)
class _Info:
    lowered: str
    bonus_string: str
    folded: str
    bonus: bytes  # bonus value per character
    found: dict[str, list[int]]  # lowered character -> ascending indices, filled on first use
    # (token, lo, hi) -> alignment. While typing, earlier tokens repeat on every keystroke.
    aligned: _Lru[tuple[str, int, int], tuple[int, tuple[int, ...]] | None]

    def positions(self, ch: str) -> list[int]:
        found = self.found.get(ch)
        if found is None:
            found = self.found[ch] = []
            i = self.lowered.find(ch)
            while i >= 0:
                found.append(i)
                i = self.lowered.find(ch, i + 1)
        return found


class _Lru[K, V](OrderedDict[K, V]):
    """A bounded cache that drops its least recently used entry.

    An OrderedDict rather than a dict: deleting a dict's first key leaves a hole that every later
    `next(iter(d))` steps over until the dict resizes, so evicting from a full dict slows down the
    longer it runs. OrderedDict evicts and refreshes in constant time.

    Callers look up with `get` and refresh a hit with `move_to_end` themselves: both run in C, and the
    name cache is consulted for every candidate on every keystroke.
    """

    def __init__(self, limit: int) -> None:
        super().__init__()
        self.limit = limit

    def store(self, key: K, value: V) -> V:
        self[key] = value
        if len(self) > self.limit:
            self.popitem(last=False)
        return value


class _Missing:
    pass


_MISSING = _Missing()  # cached values may be None, so a miss needs its own marker

_ALIGNED_MAX = 64  # per name


def _info(text: str) -> _Info:
    bonus_string = _bonus_string(text)
    bonus = bonus_string.encode().translate(_BONUS_BYTES)
    return _Info(_lower(text), bonus_string, text.casefold(), bonus, {}, _Lru(_ALIGNED_MAX))


# Names are reused on every keystroke, so their derived data is cached; bounded so it cannot grow forever.
_NAME_CACHE: _Lru[str, _Info] = _Lru(500_000)


def _name_info(text: str) -> _Info:
    info = _NAME_CACHE.get(text)
    if info is None:
        return _NAME_CACHE.store(text, _info(text))
    _NAME_CACHE.move_to_end(text)
    return info


# The most one more matched character can add; gaps and skips only subtract.
_MAX_GAIN = SCORE_MATCH + max(BONUS_START, BONUS_BOUNDARY + BONUS_CONSECUTIVE)


def _sweep(prev: dict[int, int], cands: list[int], bonus: bytes) -> tuple[dict[int, int], dict[int, int]]:
    """Best score for matching this token character at each candidate position, and its predecessor.

    `prev` holds the score after the previous character per last matched position, and `cands` the
    ascending positions holding this character; `prev` is never empty. Gaps are affine, so the best
    predecessor across a gap is a running maximum of `score - p * GAP_EXTEND` swept once over the
    candidates. Positions that nothing can reach are left out.
    """
    scores: dict[int, int] = {}
    parents: dict[int, int] = {}
    order = sorted(prev)
    first = order[0]
    start = prev[first] if first == UNMATCHED else None
    i = 1 if first == UNMATCHED else 0
    gap_key, gap_p = _NEG, UNMATCHED
    for q in cands:
        # Positions before q - 1 are reached through a gap; q - 1 itself is a consecutive run.
        while i < len(order) and order[i] < q - 1:
            key = prev[order[i]] - order[i] * GAP_EXTEND
            if key > gap_key:
                gap_key, gap_p = key, order[i]
            i += 1
        value, from_p = _NEG, NO_PREDECESSOR
        if start is not None:
            value, from_p = start, UNMATCHED
        if gap_p != UNMATCHED:
            gap_value = gap_key + GAP_START + (q - 2) * GAP_EXTEND
            if gap_value > value:
                value, from_p = gap_value, gap_p
        run = prev.get(q - 1) if q else None  # q == 0 would read the UNMATCHED state, which is the start bonus
        if run is not None:
            run_value = run + BONUS_CONSECUTIVE
            if run_value >= value:
                value, from_p = run_value, q - 1
        if from_p == NO_PREDECESSOR:
            continue
        scores[q] = value + SCORE_MATCH + bonus[q]
        parents[q] = from_p
    return scores, parents


def _prune(levels: list[dict[int, int]], need: float) -> bool:
    """Drop states that cannot reach `need`, or that a state with fewer skips at the same position beats.

    Levels are in skip order, so a state survives only when it clears `need` and beats every state at
    its position that used fewer skips. Returns whether any state survives.
    """
    seen: dict[int, int] = {}
    alive = False
    for level in levels:
        for p, score in list(level.items()):
            if score < need or seen.get(p, _NEG) >= score:
                del level[p]
            else:
                seen[p] = score
        alive = alive or bool(level)
    return alive


def _trace(backs: list[dict[tuple[int, int], tuple[int, int]]], key: tuple[int, int]) -> tuple[int, ...]:
    """Walk the winning states back row by row, collecting the positions that matched.

    A skipped character stayed on its predecessor's position, so it contributes no position.
    """
    matched: list[int] = []
    for back in reversed(backs):
        parent = back[key]
        if parent[1] != key[1]:
            matched.append(key[1])
        key = parent
    matched.reverse()
    return tuple(matched)


def _align(token: _Token, info: _Info, lo: int, hi: int) -> tuple[int, tuple[int, ...]] | None:
    """Best alignment of `token` within text[lo:hi], spending at most its skip allowance.

    After each token character, level s holds the best score that used s skips for every last matched
    text position; UNMATCHED is the position before anything has matched. Skipping a character keeps
    its predecessor's position and costs PENALTY_SKIP. Returns None when no state clears the token's
    floor.
    """
    bonus = info.bonus
    floor = token.floor
    levels: list[dict[int, int]] = [{UNMATCHED: 0}] + [{} for _ in range(token.skips)]
    backs: list[dict[tuple[int, int], tuple[int, int]]] = []
    rows = len(token.chars)
    for row, ch in enumerate(token.chars):
        found = info.positions(ch)
        cands = found[bisect_left(found, lo) : bisect_left(found, hi)]
        new_levels: list[dict[int, int]] = []
        back: dict[tuple[int, int], tuple[int, int]] = {}
        for s, prev in enumerate(levels):
            new: dict[int, int] = {}
            if s:
                for p, score in levels[s - 1].items():
                    new[p] = score + PENALTY_SKIP
                    back[s, p] = (s - 1, p)
            if prev and cands:
                scores, parents = _sweep(prev, cands, bonus)
                for q, value in scores.items():
                    if value > new.get(q, _NEG):
                        new[q] = value
                        back[s, q] = (s, parents[q])
            new_levels.append(new)
        # A state can still gain at most _MAX_GAIN per character left in the token.
        if not _prune(new_levels, floor - (rows - row - 1) * _MAX_GAIN):
            return None
        levels = new_levels
        backs.append(back)
    best, key = _NEG, (0, UNMATCHED)
    for s, level in enumerate(levels):
        for p, score in level.items():
            if p >= 0 and (score > best or (score == best and p < key[1])):
                best, key = score, (s, p)
    if key[1] == UNMATCHED or best < floor:
        return None
    return best, _trace(backs, key)


@dataclass(frozen=True, slots=True)
class _Token:
    index: int  # position in the query
    chars: str
    skips: int
    counts: Counter[str]
    ideal: int  # score against itself
    floor: float  # placements below this are dropped
    ceiling: int  # no placement scores above this


@dataclass(frozen=True, slots=True)
class _Query:
    tokens: list[_Token]
    cutoff: float
    table: str  # blanks every ASCII character that no token of the query uses
    require_all_terms: bool


# Typing a query re-derives the same prefixes on every candidate and every keystroke, so prepared
# queries are kept too, keyed by their tokens so spacing and case variants share one entry.
_QUERY_CACHE: _Lru[tuple[tuple[str, ...], int, bool], _Query] = _Lru(64)


def _token(index: int, chars: str) -> _Token:
    n = len(chars)
    # Against itself a token matches every character as one run from the start bonus, plus any word
    # boundary inside it (only after punctuation: the token is lowercased, so there is no camelCase).
    inner_boundaries = _bonus_string(chars).count("1")
    ideal = n * SCORE_MATCH + BONUS_START + (n - 1) * BONUS_CONSECUTIVE + inner_boundaries * BONUS_BOUNDARY
    ceiling = n * SCORE_MATCH + BONUS_START + (n - 1) * (BONUS_CONSECUTIVE + BONUS_BOUNDARY)
    skips = -(-n // CHARS_PER_SKIP)
    return _Token(index, chars, skips, Counter(chars), ideal, MIN_TOKEN_FRACTION * ideal, ceiling)


def _prepare(query: str, min_score: int = DEFAULT_SCORE_PERCENT, require_all_terms: bool = False) -> _Query:
    """The tokens, cutoff and memo table a query needs, computed once per distinct query and settings."""
    words = tuple(_lower(query).split())
    key = (words, min_score, require_all_terms)
    prepared = _QUERY_CACHE.get(key)
    if prepared is not None:
        _QUERY_CACHE.move_to_end(key)
        return prepared
    tokens = sorted(itertools.starmap(_token, enumerate(words)), key=lambda t: (-len(t.chars), t.index))
    # The result depends only on where query characters sit and on the bonus pattern, so names that
    # look the same through that lens ("Location 5 of Region 3" vs "... 17 of ...") share one scoring
    # run. Blanking uses a tab, which no token can contain because tokens come from split().
    used = set("".join(words))
    table = "".join(chr(c) if chr(c) in used else "\t" for c in range(128))
    cutoff = min_score * sum(t.ideal for t in tokens) / 100
    return _QUERY_CACHE.store(key, _Query(tokens, cutoff, table, require_all_terms))


def _placeable(tokens: list[_Token], lowered: str) -> tuple[list[_Token], int]:
    """The tokens that have characters enough in `lowered`, and the score their ceilings could reach.

    A token can be placed when every character left after its skips has a counterpart in the text, so
    a text shorter than that is rejected before any alignment runs.
    """
    placeable: list[_Token] = []
    ceiling = 0
    for token in tokens:
        if len(token.chars) > len(lowered) + token.skips:
            continue
        if sum(max(0, n - lowered.count(c)) for c, n in token.counts.items()) > token.skips:
            continue
        placeable.append(token)
        ceiling += token.ceiling
    return placeable, ceiling


def _best_placement(token: _Token, info: _Info, free: list[tuple[int, int]]) -> tuple[int, tuple[int, ...], int] | None:
    """The best alignment of `token` in any free range, with the index of the range it landed in.

    Alignments are cached per name and range, so a token that is unchanged between keystrokes is
    reused.
    """
    aligned = info.aligned
    best: tuple[int, tuple[int, ...], int] | None = None
    for i, (lo, hi) in enumerate(free):
        key = (token.chars, lo, hi)
        result = aligned.get(key, _MISSING)
        if isinstance(result, _Missing):
            result = aligned.store(key, _align(token, info, lo, hi))
        else:
            aligned.move_to_end(key)
        if result is not None and (best is None or result[0] > best[0]):
            best = (result[0], result[1], i)
    return best


def _score(query: _Query, info: _Info) -> tuple[int, tuple[int, ...]] | None:
    """Place every token it can and total the score, or None when the text falls short of the cutoff."""
    lowered = info.lowered
    placeable, remaining = _placeable(query.tokens, lowered)
    if remaining < query.cutoff or (query.require_all_terms and len(placeable) != len(query.tokens)):
        return None
    free = [(0, len(lowered))]
    total = 0
    starts: list[tuple[int, int]] = []  # (query index, first matched position)
    matched: list[int] = []
    for token in placeable:
        remaining -= token.ceiling
        placement = _best_placement(token, info, free)
        if placement is not None:
            score, spots, i = placement
            lo, hi = free[i]
            free[i : i + 1] = [r for r in ((lo, spots[0]), (spots[-1] + 1, hi)) if r[0] < r[1]]
            total += score
            starts.append((token.index, spots[0]))
            matched.extend(spots)
        elif query.require_all_terms:
            return None
        if total + remaining < query.cutoff:
            return None
    if len(starts) > 1:
        starts.sort()
        if all(a[1] < b[1] for a, b in itertools.pairwise(starts)):
            total += BONUS_IN_ORDER
    if total < query.cutoff:  # every token's ideal is positive, so the cutoff is too
        return None
    return total, tuple(sorted(matched))


class Matcher:
    """A query prepared once, for testing many texts one at a time: a filter rather than a ranking.

    Texts that blank and bonus alike score identically, so they share one scoring run for as long as
    the matcher lives. That memo grows with every distinct text shape it sees, so make one matcher
    per pass over the texts rather than keeping one for a whole session.
    """

    __slots__ = ("_memo", "_query")

    def __init__(self, query: str, *, min_score: int = DEFAULT_SCORE_PERCENT, require_all_terms: bool = False) -> None:
        self._query = _prepare(query, min_score, require_all_terms)
        self._memo: dict[str, tuple[int, tuple[int, ...]] | None] = {}

    def __bool__(self) -> bool:
        """Whether the query has any tokens; an empty or blank query keeps every text."""
        return bool(self._query.tokens)

    def test(self, text: str) -> Match | None:
        """How `text` matches, or None when it does not. Every text matches an empty query."""
        if not self._query.tokens:
            return Match(text, 0, ())
        result = self._scored(_name_info(text))
        return None if result is None else Match(text, result[0], result[1])

    def _scored(self, info: _Info) -> tuple[int, tuple[int, ...]] | None:
        key = info.lowered.translate(self._query.table) + info.bonus_string
        try:
            return self._memo[key]
        except KeyError:
            result = self._memo[key] = _score(self._query, info)
            return result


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
    if isinstance(matcher, LiteralMatcher):
        return heapq.nsmallest(
            limit,
            (hit for text in candidates if (hit := matcher.test(text)) is not None),
            key=lambda hit: (-hit.score, len(hit.text), hit.text.casefold(), hit.text),
        )
    scored = []
    for text in candidates:
        info = _name_info(text)
        result = matcher._scored(info)
        if result is not None:
            scored.append((-result[0], len(text), info.folded, text, result[1]))
    best = heapq.nsmallest(limit, scored)
    return [Match(text, -neg, positions) for neg, _, _, text, positions in best]
