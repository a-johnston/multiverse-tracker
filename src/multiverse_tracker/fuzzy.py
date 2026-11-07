"""fzf-style fuzzy matching. Pure Python, no Qt or Archipelago imports."""

from __future__ import annotations

import heapq
import itertools
from collections.abc import Iterable
from dataclasses import dataclass

SCORE_MATCH = 16
GAP_START = -3
GAP_EXTEND = -1
BONUS_START = 16  # query character matches the very first character of the text
BONUS_BOUNDARY = (
    8  # match follows a non-alphanumeric character or a lower-to-upper transition
)
BONUS_CONSECUTIVE = 5  # match directly follows the previous matched character

_NEG = -(10**9)


@dataclass(frozen=True, slots=True)
class Match:
    text: str
    score: int
    positions: tuple[int, ...]


def _lower(text: str) -> str:
    lowered = text.lower()
    if len(lowered) != len(
        text
    ):  # a few characters lowercase to several; keep indices aligned
        lowered = "".join(c.lower()[0] if len(c.lower()) == 1 else c for c in text)
    return lowered


_BONUS_VALUE = {"0": 0, "1": BONUS_BOUNDARY, "2": BONUS_START}


def _bonus_string(text: str) -> str:
    """One digit per character: '2' start, '1' word boundary, '0' none."""
    if not text:
        return ""
    return "2" + "".join(
        "1" if not prev.isalnum() or (prev.islower() and ch.isupper()) else "0"
        for prev, ch in itertools.pairwise(text)
    )


# Per-name precomputed (lowercased, bonus string, casefolded). Names are reused on every
# keystroke, so this is the "cache lowercase names" step; bounded so it cannot grow forever.
_NAME_CACHE: dict[str, tuple[str, str, str]] = {}
_NAME_CACHE_MAX = 500_000


def _name_info(text: str) -> tuple[str, str, str]:
    info = _NAME_CACHE.get(text)
    if info is None:
        if len(_NAME_CACHE) >= _NAME_CACHE_MAX:
            _NAME_CACHE.clear()
        info = _NAME_CACHE[text] = (_lower(text), _bonus_string(text), text.casefold())
    return info


def _is_subsequence(query: str, lowered: str) -> bool:
    pos = -1
    for ch in query:
        pos = lowered.find(ch, pos + 1)
        if pos < 0:
            return False
    return True


def _score(query: str, lowered: str, bonus_string: str) -> tuple[int, tuple[int, ...]]:
    """Best alignment of query as a subsequence of text. Assumes the subsequence exists."""
    m, n = len(query), len(lowered)
    bonus = [_BONUS_VALUE[c] for c in bonus_string]
    # M[i][j]: best score with query[i] matched at text[j].
    # G[i][j]: best score for query[:i+1] when text[j] is a skipped character after the last match.
    M = [[_NEG] * n for _ in range(m)]
    G = [[_NEG] * n for _ in range(m)]
    for i in range(m):
        qc = query[i]
        Mi, Gi = M[i], G[i]
        # The first query character uses base=0; previous rows are only read for i > 0.
        prevM, prevG = M[i - 1], G[i - 1]
        for j in range(i, n - (m - i) + 1):
            if lowered[j] == qc:
                if i == 0:
                    base = 0
                else:
                    base = max(prevM[j - 1] + BONUS_CONSECUTIVE, prevG[j - 1])
                if base > _NEG // 2:
                    Mi[j] = base + SCORE_MATCH + bonus[j]
        for j in range(1, n):
            Gi[j] = max(Mi[j - 1] + GAP_START, Gi[j - 1] + GAP_EXTEND, _NEG)
    # Walk back from the best final cell.
    last = M[m - 1]
    j = max(range(n), key=lambda k: (last[k], -k))
    best = last[j]
    positions = [j]
    for i in range(m - 1, 0, -1):
        prevM, prevG = M[i - 1], G[i - 1]
        need = M[i][j] - SCORE_MATCH - bonus[j]
        if prevM[j - 1] + BONUS_CONSECUTIVE == need:
            j -= 1
        else:
            k = j - 1  # walk through the gap to the match that started it
            while prevG[k] != prevM[k - 1] + GAP_START:
                k -= 1
            j = k - 1
        positions.append(j)
    positions.reverse()
    return best, tuple(positions)


def match(query: str, candidates: Iterable[str], limit: int = 50) -> list[Match]:
    """Fuzzy-match query against candidates, best first.

    Ordering: higher score, then shorter text, then alphabetical. An empty query returns
    the first `limit` candidates alphabetically.
    """
    if not query:
        ordered = heapq.nsmallest(limit, candidates, key=lambda t: (t.casefold(), t))
        return [Match(t, 0, ()) for t in ordered]
    q = _lower(query)
    # The alignment depends only on where query characters sit and on the bonus pattern, so
    # names that look the same through that lens ("Location 5 of Region 3" vs "... 17 of ...")
    # share one DP run. The key blanks every ASCII character that is not in the query.
    qset = set(q)
    filler = next(chr(c) for c in range(1, 128) if chr(c) not in qset)
    table = "".join(chr(c) if chr(c) in qset else filler for c in range(128))
    memo: dict[str, tuple[int, tuple[int, ...]] | None] = {}
    scored = []
    for text in candidates:
        lowered, bonus, folded = _name_info(text)
        key = lowered.translate(table) + bonus
        try:
            result = memo[key]
        except KeyError:
            if _is_subsequence(q, lowered):
                result = _score(q, lowered, bonus)
            else:
                result = None
            memo[key] = result
        if result is not None:
            scored.append((-result[0], len(text), folded, text, result[1]))
    best = heapq.nsmallest(limit, scored)
    return [Match(text, -neg, positions) for neg, _, _, text, positions in best]
