from multiverse_tracker.session.seed_store import SeedData, SeedStore


def test_seed_store_keys_by_seed_team_slot(tmp_path):
    store = SeedStore(tmp_path / "seeds.json")
    store.save("a/../b", 0, 1, SeedData({123}, ["Lamp"]))
    assert store.load("a/../b", 0, 1) == SeedData({123}, ["Lamp"])
    for key in [("other", 0, 1), ("a/../b", 1, 1), ("a/../b", 0, 2)]:
        assert store.load(*key) == SeedData()
    assert SeedStore(store.path).load("a/../b", 0, 1).ignored == {123}


def test_assignments_persist_per_seed(tmp_path):
    store = SeedStore(tmp_path / "s.json")
    store.save("seed", 0, 1, SeedData(assignments={"Bob": "Alice"}))
    assert SeedStore(store.path).load("seed", 0, 1).assignments == {"Bob": "Alice"}
    assert store.load("seed", 0, 2).assignments == {"Bob": "Alice"}
    assert store.load("other", 0, 1).assignments == {}


def test_corrupt_store_is_friendly(tmp_path):
    path = tmp_path / "s.json"
    path.write_text("{bad")
    assert SeedStore(path).load("seed", 0, 1) == SeedData()
