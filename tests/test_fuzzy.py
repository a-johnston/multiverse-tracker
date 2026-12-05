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


def test_minimum_score_can_reject_typo_matches_without_changing_defaults():
    names = ["Swird Chest", "Sword Chest"]
    assert [m.text for m in match("sword", names)] == ["Sword Chest", "Swird Chest"]
    assert [m.text for m in match("sword", names, options=fuzzy.SearchOptions(min_score=90))] == ["Sword Chest"]
    assert fuzzy.Matcher("sword").test("Swird Chest")


def test_require_all_terms_rejects_partial_matches_but_allows_typos():
    matcher = fuzzy.Matcher("forest sword chest", require_all_terms=True)
    assert not matcher.test("Chest (Sword) - Lost Woods Upper")
    assert matcher.test("Chest (Sword) - Frest Temple")
    assert fuzzy.Matcher("forest forest").test("Forest")
    assert not fuzzy.Matcher("forest forest", require_all_terms=True).test("Forest")


def test_literal_matching_requires_case_insensitive_contiguous_terms_and_highlights_them():
    options = fuzzy.SearchOptions(fuzzy=False)
    result = match("ÉC sword", ["Sword in Éclair", "É c / sword", "Éclair", "Swird in Éclair"], options=options)
    assert [m.text for m in result] == ["Sword in Éclair"]
    assert result[0].positions == (0, 1, 2, 3, 4, 9, 10)
    phrase = options.matcher(["cave key"])
    assert phrase.test("Old Cave Key")
    assert not phrase.test("Cave - Key")


@pytest.mark.parametrize("query", ["boss key forest temple", "frest tmple", "gs kak", "zz qq", "deku"])
def test_matcher_agrees_with_match(query):
    rows = [f"{loc} | finder Bob | item Lantern" for loc in OOT[:1500]]
    ranked = {m.text: m for m in match(query, rows, limit=len(rows))}
    matcher = fuzzy.Matcher(query)
    tested = {text: m for text in rows if (m := matcher.test(text))}
    assert tested == ranked


def test_a_blank_matcher_keeps_everything():
    matcher = fuzzy.Matcher("   ")
    assert not matcher
    assert matcher.test("anything") == fuzzy.Match("anything", 0, ())
    assert fuzzy.Matcher("greg")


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


def test_swapped_letters_do_not_jump_to_a_later_word():
    # A plain greedy scan would take "e" from "Temple" and "t" from "Chest", claiming the whole name.
    assert match("forset", ["Forest Temple Boss Key Chest"])[0].positions == (0, 1, 2, 3, 5)


@pytest.mark.parametrize(
    "query, positions",
    [
        ("tample", (0, 2, 3, 4, 5)),  # wrong letter: skipped in both the query and the text
        ("tempple", (0, 1, 2, 3, 4, 5)),  # extra letter: skipped in the query only
    ],
)
def test_typos_keep_the_run_going(query, positions):
    assert match(query, ["Temple of Time"])[0].positions == positions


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


@pytest.mark.benchmark
@pytest.mark.parametrize("query", ["lw", "chest", "boss key forest temple", "forset tmple chst", "gs house window"])
def test_typing_into_a_real_location_list_fits_a_frame(query):
    # One game's locations is about the largest list searched. Typing the query one character at a time,
    # the slowest keystroke must stay well inside a frame. Best of three runs to reduce noise.
    best = float("inf")
    for _ in range(3):
        slowest = 0.0
        for end in range(1, len(query) + 1):
            start = time.perf_counter()
            match(query[:end], OOT)
            slowest = max(slowest, time.perf_counter() - start)
        best = min(best, slowest)
    assert best < 0.025
