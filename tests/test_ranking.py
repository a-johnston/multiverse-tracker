from test_engine import ALL_LOCATIONS, ITEM_IDS, loc_id, received

from multiverse_tracker.engine.ranking import best_hint_item


def test_prefers_larger_unlock_and_skips_hinted_items(engine):
    assert best_hint_item(engine, "Alice", [], ALL_LOCATIONS, set()) == ITEM_IDS["Cave Key"]
    assert best_hint_item(engine, "Alice", [], ALL_LOCATIONS, {ITEM_IDS["Cave Key"]}) == ITEM_IDS["Lamp"]


def test_received_items_enable_chain_and_ties_use_item_name(engine):
    items = [received("Left Half")]
    assert best_hint_item(engine, "Alice", items, ALL_LOCATIONS, set()) == ITEM_IDS["Right Half"]
    missing = {loc_id(engine, name) for name in ("Vault 1", "Tower 1")}
    assert best_hint_item(engine, "Alice", items, missing, set()) == ITEM_IDS["Lamp"]


def test_no_single_item_unlocks_anything(engine):
    items = [received("Cave Key"), received("Lamp")]
    assert best_hint_item(engine, "Alice", items, ALL_LOCATIONS, set()) is None
