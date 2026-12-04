import dataclasses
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
    # Typing derives tokens once per query; a cleared cache means a fresh derivation.
    prepared = fuzzy._prepare("chest zone")
    assert fuzzy._prepare("chest zone") is prepared
    fuzzy._QUERY_CACHE.clear()
    assert fuzzy._prepare("chest zone") is not prepared


def test_minimum_score_can_reject_typo_matches_without_changing_defaults():
    names = ["Swird Chest", "Sword Chest"]
    assert [m.text for m in match("sword", names)] == ["Sword Chest", "Swird Chest"]
    assert [m.text for m in match("sword", names, options=fuzzy.SearchOptions(min_score=90))] == ["Sword Chest"]
    assert fuzzy.Matcher("sword").test("Swird Chest")  # strict query cache doesn't affect other matchers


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


def test_query_spacing_and_case_share_a_prepared_query():
    assert fuzzy._prepare(" Chest  zone ") is fuzzy._prepare("chest zone")


def test_filtering_a_table_row_by_row_derives_the_query_once(monkeypatch):
    # Pane filters match one row per call on every keystroke, so the query must be derived once per
    # keystroke instead of once per row. Counting derivations guards that without a timing limit.
    rows = [f"{loc} | finder Bob | item Lantern" for loc in OOT[:1500]]
    query = "boss key forest temple"
    _clear_caches()
    expected = len(match(query, rows, limit=len(rows)))
    _clear_caches()
    derived = []
    real_token = fuzzy._token
    monkeypatch.setattr(fuzzy, "_token", lambda index, chars: derived.append(chars) or real_token(index, chars))
    kept = [row for row in rows if match(query, [row], limit=1)]
    assert len(kept) == expected
    assert sorted(derived) == sorted(query.split())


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


def test_matcher_scores_each_text_shape_once(monkeypatch):
    # Rows that differ only in characters the query doesn't use share one scoring run.
    _clear_caches()
    calls = []
    real_score = fuzzy._score
    monkeypatch.setattr(fuzzy, "_score", lambda *args: calls.append(args) or real_score(*args))
    matcher = fuzzy.Matcher("loc reg")
    kept = [text for text in NAMES_20K[:500] if matcher.test(text)]
    assert len(kept) == 500
    assert len(calls) < 50


@pytest.mark.parametrize("chars", ["a", "greg", "aaaa", "c-3po", "deku.stick", "x_y_z", "1st"])
def test_token_ideal_is_its_score_against_itself(chars):
    # The ideal is arithmetic; it must equal the alignment of the token against its own text.
    token = fuzzy._token(0, chars)
    exact = dataclasses.replace(token, skips=0, floor=fuzzy._NEG)
    result = fuzzy._align(exact, fuzzy._info(chars), 0, len(chars))
    assert result is not None
    assert result[0] == token.ideal


def test_name_cache_keeps_recently_used_names(monkeypatch):
    monkeypatch.setattr(fuzzy._NAME_CACHE, "limit", 2)
    _clear_caches()
    a = fuzzy._name_info("a")
    fuzzy._name_info("b")
    assert fuzzy._name_info("a") is a  # a hit refreshes "a", so "b" is now the oldest
    fuzzy._name_info("c")
    assert list(fuzzy._NAME_CACHE) == ["a", "c"]
    _clear_caches()


def test_a_failed_alignment_is_cached(monkeypatch):
    # None means "no alignment", not "not cached", so a hopeless token is not re-aligned every keystroke.
    # The text has a, b and c (d is within the skip allowance) but spread too far apart to place.
    text = "a" + "x" * 20 + "b" + "x" * 20 + "c"
    _clear_caches()
    assert match("abcd", [text]) == []
    assert list(fuzzy._name_info(text).aligned.values()) == [None]
    calls = []
    real_align = fuzzy._align
    monkeypatch.setattr(fuzzy, "_align", lambda *args: calls.append(args) or real_align(*args))
    assert match("abcd", [text]) == []
    assert calls == []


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
