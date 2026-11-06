import time

from multiverse_tracker.fuzzy import match

NAMES = ["Golden Scale", "Greg the Green Rupee", "Big Red Rug", "Bag of Gregarious Eggs"]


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
    assert [m.text for m in match("", NAMES, limit=2)] == ["Bag of Gregarious Eggs", "Big Red Rug"]


def test_ties_prefer_shorter_then_alphabetical():
    result = match("a", ["ab", "a", "aa", "ac"])
    assert [m.text for m in result] == ["a", "aa", "ab", "ac"]


def test_limit_applies():
    assert len(match("e", NAMES, limit=2)) == 2


def test_twenty_thousand_candidates_are_fast():
    names = [f"Location {i} of Region {i % 97}" for i in range(20_000)]
    start = time.perf_counter()
    match("reg 42", names)
    assert time.perf_counter() - start < 0.1
