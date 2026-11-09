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
from collections import Counter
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
MIN_QUERY_FRACTION = 0.5  # weaker texts are not matches at all

_NEG = -(10**9)


@dataclass(frozen=True, slots=True)
class Match:
    text: str
    score: int
    positions: tuple[int, ...]


def _lower(text: str) -> str:
    lowered = text.lower()
    if len(lowered) != len(text):  # a few characters lowercase to several; keep indices aligned
        lowered = "".join(c.lower()[0] if len(c.lower()) == 1 else c for c in text)
    return lowered


_BONUS_VALUE = {"0": 0, "1": BONUS_BOUNDARY, "2": BONUS_START}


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
    aligned: dict[tuple[str, int, int], tuple[int, tuple[int, ...]] | None]

    def positions(self, ch: str) -> list[int]:
        found = self.found.get(ch)
        if found is None:
            found = self.found[ch] = []
            i = self.lowered.find(ch)
            while i >= 0:
                found.append(i)
                i = self.lowered.find(ch, i + 1)
        return found


def _info(text: str) -> _Info:
    bonus_string = _bonus_string(text)
    return _Info(_lower(text), bonus_string, text.casefold(), bonus_string.encode().translate(_BONUS_BYTES), {}, {})


# Names are reused on every keystroke, so their derived data is cached; bounded so it cannot grow forever.
_NAME_CACHE: dict[str, _Info] = {}
_NAME_CACHE_MAX = 500_000
_ALIGNED_MAX = 64  # per name


def _name_info(text: str) -> _Info:
    info = _NAME_CACHE.get(text)
    if info is None:
        if len(_NAME_CACHE) >= _NAME_CACHE_MAX:
            _NAME_CACHE.clear()
        info = _NAME_CACHE[text] = _info(text)
    return info


# The most one more matched character can add; gaps and skips only subtract.
_MAX_GAIN = SCORE_MATCH + max(BONUS_START, BONUS_BOUNDARY + BONUS_CONSECUTIVE)


def _align(token: str, info: _Info, lo: int, hi: int, skips: int, floor: float) -> tuple[int, tuple[int, ...]] | None:
    """Best alignment of token within text[lo:hi], skipping at most `skips` token characters.

    Only text positions holding a token character are visited. After each token character, level s
    holds, for each index p of the last matched text character, the best score using s skips; p is -1
    before anything has matched. Gaps are affine, so the best predecessor across a gap is a running
    maximum of score - p * GAP_EXTEND and each row is one sweep. States that cannot reach `floor`, or
    that a state with fewer skips at the same p beats, are pruned. Returns None below floor.
    """
    bonus = info.bonus
    levels: list[dict[int, int]] = [{-1: 0}] + [{} for _ in range(skips)]
    backs: list[dict[tuple[int, int], tuple[int, int]]] = []
    for row, ch in enumerate(token):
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
                order = sorted(prev)
                start = prev.get(-1)
                i = 1 if order[0] < 0 else 0
                gap_key, gap_p = _NEG, -1
                for q in cands:
                    while i < len(order) and order[i] < q - 1:
                        p = order[i]
                        key = prev[p] - p * GAP_EXTEND
                        if key > gap_key:
                            gap_key, gap_p = key, p
                        i += 1
                    value, from_p = _NEG, -2
                    if start is not None:
                        value, from_p = start, -1
                    if gap_p >= 0 and gap_key + GAP_START + (q - 2) * GAP_EXTEND > value:
                        value, from_p = gap_key + GAP_START + (q - 2) * GAP_EXTEND, gap_p
                    run = prev.get(q - 1) if q else None
                    if run is not None and run + BONUS_CONSECUTIVE >= value:
                        value, from_p = run + BONUS_CONSECUTIVE, q - 1
                    if from_p == -2:
                        continue
                    value += SCORE_MATCH + bonus[q]
                    if value > new.get(q, _NEG):
                        new[q] = value
                        back[s, q] = (s, from_p)
            new_levels.append(new)
        need = floor - (len(token) - row - 1) * _MAX_GAIN
        seen: dict[int, int] = {}
        alive = False
        for new in new_levels:
            for p in [p for p, v in new.items() if v < need or seen.get(p, _NEG) >= v]:
                del new[p]
            for p, v in new.items():
                if v > seen.get(p, _NEG):
                    seen[p] = v
            alive = alive or bool(new)
        if not alive:
            return None
        levels = new_levels
        backs.append(back)
    best, key = _NEG, (0, -1)
    for s, level in enumerate(levels):
        for p, score in level.items():
            if p >= 0 and (score > best or (score == best and p < key[1])):
                best, key = score, (s, p)
    if key[1] < 0 or best < floor:
        return None
    matched = []
    for back in reversed(backs):
        prev = back[key]
        if prev[1] != key[1]:
            matched.append(key[1])
        key = prev
    matched.reverse()
    return best, tuple(matched)


@dataclass(frozen=True, slots=True)
class _Token:
    index: int  # position in the query
    chars: str
    skips: int
    counts: Counter[str]
    ideal: int  # score against itself
    floor: float  # placements below this are dropped
    ceiling: int  # no placement scores above this


def _tokens(query: str) -> list[_Token]:
    tokens = []
    for index, chars in enumerate(_lower(query).split()):
        own = _info(chars)
        result = _align(chars, own, 0, len(chars), 0, _NEG)
        ideal = result[0] if result else 0
        ceiling = len(chars) * SCORE_MATCH + BONUS_START + (len(chars) - 1) * (BONUS_CONSECUTIVE + BONUS_BOUNDARY)
        skips = -(-len(chars) // CHARS_PER_SKIP)
        tokens.append(_Token(index, chars, skips, Counter(chars), ideal, MIN_TOKEN_FRACTION * ideal, ceiling))
    tokens.sort(key=lambda t: (-len(t.chars), t.index))  # longest first, ties in query order
    return tokens


def _score(tokens: list[_Token], info: _Info, cutoff: float) -> tuple[int, tuple[int, ...]] | None:
    """Place every token it can and total the score, or None when the text falls short of cutoff."""
    lowered = info.lowered
    placeable = [t for t in tokens if sum(max(0, n - lowered.count(c)) for c, n in t.counts.items()) <= t.skips]
    remaining = sum(t.ceiling for t in placeable)
    if remaining < cutoff:
        return None
    free = [(0, len(info.lowered))]
    total = 0
    starts: list[tuple[int, int]] = []  # (query index, first matched position)
    matched: list[int] = []
    aligned = info.aligned
    if len(aligned) > _ALIGNED_MAX:
        aligned.clear()
    for token in placeable:
        remaining -= token.ceiling
        best = None
        for i, (lo, hi) in enumerate(free):
            key = (token.chars, lo, hi)
            try:
                result = aligned[key]
            except KeyError:
                result = aligned[key] = _align(token.chars, info, lo, hi, token.skips, token.floor)
            if result is not None and (best is None or result[0] > best[0]):
                best = (result[0], result[1], i)
        if best is not None:
            score, spots, i = best
            lo, hi = free[i]
            free[i : i + 1] = [r for r in ((lo, spots[0]), (spots[-1] + 1, hi)) if r[0] < r[1]]
            total += score
            starts.append((token.index, spots[0]))
            matched.extend(spots)
        if total + remaining < cutoff:
            return None
    if len(starts) >= 2:
        starts.sort()
        if all(a[1] < b[1] for a, b in itertools.pairwise(starts)):
            total += BONUS_IN_ORDER
    if total <= 0 or total < cutoff:
        return None
    return total, tuple(sorted(matched))


def match(query: str, candidates: Iterable[str], limit: int = 50) -> list[Match]:
    """Fuzzy-match query against candidates, best first.

    Ordering: higher score, then shorter text, then alphabetical. An empty query returns
    the first `limit` candidates alphabetically.
    """
    tokens = _tokens(query)
    if not tokens:
        ordered = heapq.nsmallest(limit, candidates, key=lambda t: (t.casefold(), t))
        return [Match(t, 0, ()) for t in ordered]
    cutoff = MIN_QUERY_FRACTION * sum(t.ideal for t in tokens)
    # The result depends only on where query characters sit and on the bonus pattern, so names that
    # look the same through that lens ("Location 5 of Region 3" vs "... 17 of ...") share one run.
    # The key blanks every ASCII character that is not in the query.
    qset = set("".join(t.chars for t in tokens))
    filler = next(chr(c) for c in range(1, 128) if chr(c) not in qset)
    table = "".join(chr(c) if chr(c) in qset else filler for c in range(128))
    memo: dict[str, tuple[int, tuple[int, ...]] | None] = {}
    scored = []
    for text in candidates:
        info = _name_info(text)
        key = info.lowered.translate(table) + info.bonus_string
        try:
            result = memo[key]
        except KeyError:
            result = memo[key] = _score(tokens, info, cutoff)
        if result is not None:
            scored.append((-result[0], len(text), info.folded, text, result[1]))
    best = heapq.nsmallest(limit, scored)
    return [Match(text, -neg, positions) for neg, _, _, text, positions in best]
