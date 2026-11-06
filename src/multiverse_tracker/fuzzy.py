"""fzf-style fuzzy matching. Pure Python, no Qt or Archipelago imports."""

from __future__ import annotations

import heapq
from collections.abc import Iterable
from dataclasses import dataclass

SCORE_MATCH = 16
GAP_START = -3
GAP_EXTEND = -1
BONUS_START = 16  # query character matches the very first character of the text
BONUS_BOUNDARY = 8  # match follows a non-alphanumeric character or a lower-to-upper transition
BONUS_CONSECUTIVE = 5  # match directly follows the previous matched character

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


def _bonuses(text: str) -> list[int]:
    result = []
    prev = ""
    for i, ch in enumerate(text):
        if i == 0:
            result.append(BONUS_START)
        elif not prev.isalnum() or (prev.islower() and ch.isupper()):
            result.append(BONUS_BOUNDARY)
        else:
            result.append(0)
        prev = ch
    return result


def _is_subsequence(query: str, lowered: str) -> bool:
    pos = -1
    for ch in query:
        pos = lowered.find(ch, pos + 1)
        if pos < 0:
            return False
    return True


def _score(query: str, text: str, lowered: str) -> tuple[int, tuple[int, ...]]:
    """Best alignment of query as a subsequence of text. Assumes the subsequence exists."""
    m, n = len(query), len(text)
    bonus = _bonuses(text)
    # M[i][j]: best score with query[i] matched at text[j].
    # G[i][j]: best score for query[:i+1] when text[j] is a skipped character after the last match.
    M = [[_NEG] * n for _ in range(m)]
    G = [[_NEG] * n for _ in range(m)]
    for i in range(m):
        qc = query[i]
        Mi, Gi = M[i], G[i]
        prevM = M[i - 1] if i else None
        prevG = G[i - 1] if i else None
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
            while not (prevG[k] == prevM[k - 1] + GAP_START):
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
    scored = []
    for text in candidates:
        lowered = _lower(text)
        if not _is_subsequence(q, lowered):
            continue
        score, positions = _score(q, text, lowered)
        scored.append((-score, len(text), text.casefold(), text, positions))
    best = heapq.nsmallest(limit, scored, key=lambda s: s[:4])
    return [Match(text, -neg, positions) for neg, _, _, text, positions in best]
