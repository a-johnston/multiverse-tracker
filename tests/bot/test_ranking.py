from test_engine import ALL_LOCATIONS, received

from multiverse_tracker.bot.ranking import rank


def test_prefers_unlock_and_chain_necessity(engine):
    results = rank(engine, "Alice", [], ALL_LOCATIONS, set())
    assert [r.name for r in results][:2] == ["Cave Key", "Lamp"]
    results = rank(
        engine, "Alice", [received("Cave Key"), received("Lamp")], ALL_LOCATIONS, set()
    )
    assert [r.name for r in results] == ["Left Half", "Right Half"]
    assert results[0].unlock == 0 and results[0].necessity == 4
    assert "unlock" in results[0].reason()


def test_half_chain_received_and_open_exclusions(engine):
    results = rank(engine, "Alice", [received("Left Half")], ALL_LOCATIONS, {7770000})
    assert "Left Half" not in [r.name for r in results] and "Cave Key" not in [
        r.name for r in results
    ]
    assert next(r for r in results if r.name == "Right Half").unlock == 4
    all_items = [received(n) for n in ["Cave Key", "Lamp", "Left Half", "Right Half"]]
    assert rank(engine, "Alice", all_items, ALL_LOCATIONS, set()) == []
