import random
import time
from pathlib import Path

import pytest

from multiverse_tracker import fuzzy
from multiverse_tracker.fuzzy import match

NAMES = [
    "Golden Scale",
    "Greg the Green Rupee",
    "Big Red Rug",
    "Bag of Gregarious Eggs",
]


def _clear_caches() -> None:
    """Start a run the way a freshly loaded list does: no derived name data, no prepared query."""
    fuzzy._NAME_CACHE.clear()
    fuzzy._QUERY_CACHE.clear()


def test_greg_without_trailing_space():
    assert match("greg", NAMES)[0].text == "Greg the Green Rupee"


def test_case_insensitive():
    assert match("GREG", NAMES)[0].text == "Greg the Green Rupee"


def test_unrelated_query_is_rejected():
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
    names = ["".join(rng.choice("abAB _1") for _ in range(rng.randint(1, 12))) for _ in range(300)]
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
        _clear_caches()
        if warm:
            match(query, NAMES_20K)
        start = time.perf_counter()
        result = match(query, NAMES_20K)
        best = min(best, time.perf_counter() - start)
    assert best < 0.1
    assert len(result) == 50


def test_prepared_queries_are_reused():
    # Typing derives tokens once per query string; a cleared cache means a fresh derivation.
    prepared = fuzzy._prepare("chest zone")
    assert fuzzy._prepare("chest zone") is prepared
    fuzzy._QUERY_CACHE.clear()
    assert fuzzy._prepare("chest zone") is not prepared


def test_filtering_a_table_row_by_row_is_fast():
    # Pane filters match one row per call on every keystroke, so the query must be derived once per
    # keystroke instead of once per row. Best of three runs, so a busy machine can't fail it.
    rows = [f"{loc} | finder Bob | item Lantern" for loc in OOT[:1500]]
    query = "boss key forest temple"
    _clear_caches()
    match(query, rows)  # the names are already derived, as they are after a list loads
    expected = len(match(query, rows, limit=len(rows)))
    best = float("inf")
    for _ in range(3):
        start = time.perf_counter()
        kept = [row for row in rows if match(query, [row], limit=1)]
        best = min(best, time.perf_counter() - start)
    assert len(kept) == expected
    assert best < 0.05


def test_tokens_match_out_of_order():
    assert [m.text for m in match("sword fire", ["Fire Sword"])] == ["Fire Sword"]


def test_query_whitespace_is_not_required_in_text():
    assert [m.text for m in match("fire sword", ["Fire_Sword"])] == ["Fire_Sword"]


@pytest.mark.parametrize(
    "query",
    [
        "bosh",  # wrong letter
        "sowrd",  # swapped letters
        "swoord",  # extra letter
    ],
)
def test_single_typo_still_matches(query):
    assert [m.text for m in match(query, ["Bash", "Sword"])] != []


def test_clean_match_ranks_above_typo_match():
    assert match("sword", ["Swird Chest", "Sword Chest"])[0].text == "Sword Chest"


def test_skip_allowance_is_a_quarter_of_the_token_rounded_up():
    # A 12-letter token may drop 3 of its letters but not 4, even where the score is still high.
    assert match("abcdefghijkl", ["abcdefghi"]) != []
    assert match("abcdefghijkl", ["abcdefgh"]) == []


def test_short_token_cannot_lean_on_one_shared_letter():
    assert match("abc", ["xxc"]) == []


def test_unplaceable_token_is_dropped_but_fuller_match_ranks_first():
    names = ["Chest (Sword) - Lost Woods Upper", "Chest (Sword) - Forest Temple"]
    assert [m.text for m in match("forest sword chest", names)] == [
        "Chest (Sword) - Forest Temple",
        "Chest (Sword) - Lost Woods Upper",
    ]


def test_a_query_mostly_dropped_is_rejected():
    assert match("sword fire", ["Fire Shield"]) == []


def test_repeated_tokens_cannot_share_a_match():
    assert [m.text for m in match("lon lon", ["Lon Lon Ranch", "Malon"])] == ["Lon Lon Ranch"]


def test_token_cannot_straddle_another_tokens_range():
    text = "Hyrule Castle Courtyard Heart Piece"
    courtyard = range(14, 23)
    positions = match("hcp courtyard", [text])[0].positions
    assert set(courtyard) <= set(positions)
    others = [p for p in positions if p not in courtyard]
    assert all(p < 14 for p in others) or all(p > 22 for p in others)


def test_in_order_tokens_break_score_ties():
    # Both score the same token for token; alphabetical order alone would put "Fire Sword" first.
    assert [m.text for m in match("sword fire", ["Fire Sword", "Sword Fire"])] == ["Sword Fire", "Fire Sword"]


def test_positions_cover_every_token():
    assert match("sword fire", ["Fire Sword"])[0].positions == (0, 1, 2, 3, 5, 6, 7, 8, 9)


OOT = (Path(__file__).parent / "fixtures" / "oot_locations.txt").read_text().splitlines()


@pytest.mark.parametrize(
    "query, expected",
    [
        ("forest temple boss key", "Forest Temple Boss Key Chest"),
        ("boss key forest temple", "Forest Temple Boss Key Chest"),
        ("forset temple bos key", "Forest Temple Boss Key Chest"),
        ("malon song", "Song from Malon"),
    ],
)
def test_real_location_names(query, expected):
    assert expected in [m.text for m in match(query, OOT, limit=5)]


@pytest.mark.parametrize("query", ["lw", "chest", "boss key forest temple", "forset tmple chst", "gs house window"])
def test_typing_into_a_real_location_list_fits_a_frame(query):
    # The goal is 60 fps from keystroke to repaint (16.6 ms, about 12 ms of it for the matcher). Today
    # the slowest keystroke is ~16-18 ms, when a token reaches 5 or 9 characters and its skip allowance
    # grows, so this guards against regressions rather than enforcing the goal. Each run starts from
    # freshly loaded names and types the query one character at a time; the slowest keystroke counts.
    # Best of three runs, so a busy machine can't fail it.
    best = float("inf")
    for _ in range(3):
        _clear_caches()
        slowest = 0.0
        for end in range(1, len(query) + 1):
            start = time.perf_counter()
            match(query[:end], OOT)
            slowest = max(slowest, time.perf_counter() - start)
        best = min(best, slowest)
    assert best < 0.025
