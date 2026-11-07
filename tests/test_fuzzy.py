import random
import time

import pytest

from multiverse_tracker import fuzzy
from multiverse_tracker.fuzzy import match

NAMES = [
    "Golden Scale",
    "Greg the Green Rupee",
    "Big Red Rug",
    "Bag of Gregarious Eggs",
]


def test_greg_without_trailing_space():
    assert match("greg", NAMES)[0].text == "Greg the Green Rupee"


def test_case_insensitive():
    assert match("GREG", NAMES)[0].text == "Greg the Green Rupee"


def test_subsequence_required():
    assert match("zzz", NAMES) == []


def test_word_boundary_beats_mid_word():
    assert match("gr", ["Bigram", "Green"])[0].text == "Green"


def test_consecutive_beats_scattered():
    assert match("lamp", ["Lamp Oil", "Large Amphora Map"])[0].text == "Lamp Oil"


def test_positions_mark_matched_characters():
    assert match("gtg", ["Greg the Green"])[0].positions == (0, 5, 9)


def test_empty_query_returns_alphabetical_limited():
    assert [m.text for m in match("", NAMES, limit=2)] == [
        "Bag of Gregarious Eggs",
        "Big Red Rug",
    ]


def test_ties_prefer_shorter_then_alphabetical():
    result = match("a", ["ab", "a", "aa", "ac"])
    assert [m.text for m in result] == ["a", "aa", "ab", "ac"]


def test_limit_applies():
    assert len(match("e", NAMES, limit=2)) == 2


def test_non_ascii_text_matches_with_original_positions():
    result = match("éc", ["Éclair", "Cafe"])
    assert [m.text for m in result] == ["Éclair"]
    assert result[0].positions == (0, 1)


def test_multi_character_lowercase_keeps_positions_aligned():
    # "İ".lower() is two characters; indices must still point into the original text.
    result = match("stan", ["İstanbul"])
    assert result[0].positions == (1, 2, 3, 4)


def test_shared_alignments_match_individual_results():
    rng = random.Random(7)
    names = [
        "".join(rng.choice("abAB _1") for _ in range(rng.randint(1, 12)))
        for _ in range(300)
    ]
    names += [f"Chest {i} of Zone {i % 5}" for i in range(50)]
    for query in ["a", "ab", "a b", "b_1", "chest zone", "c 1"]:
        batch = match(query, names, limit=len(names))
        individual = {n: match(query, [n]) for n in names}
        for m in batch:
            assert [m] == individual[m.text]
        assert len(batch) == sum(1 for n in names if individual[n])


NAMES_20K = [f"Location {i} of Region {i % 97}" for i in range(20_000)]


def test_twenty_thousand_candidates_are_fast():
    start = time.perf_counter()
    match("reg 42", NAMES_20K)
    assert time.perf_counter() - start < 0.1


@pytest.mark.parametrize("query", ["o", "e", "lo", "reg", "l o r", "location region"])
@pytest.mark.parametrize("warm", [False, True], ids=["cold_cache", "warm_cache"])
def test_broad_queries_over_twenty_thousand_candidates_are_fast(query, warm):
    # Warm reflects real use (the same names are searched on every keystroke);
    # cold is the first keystroke after the names load.
    # Best of three, so a busy machine can't fail it. The limit itself stays put.
    best = float("inf")
    for _ in range(3):
        fuzzy._NAME_CACHE.clear()
        if warm:
            match(query, NAMES_20K)
        start = time.perf_counter()
        result = match(query, NAMES_20K)
        best = min(best, time.perf_counter() - start)
    assert best < 0.1
    assert len(result) == 50
