import pytest

from multiverse_tracker.address import InvalidAddress, normalize


@pytest.mark.parametrize("raw,want", [
    ("57814", "archipelago.gg:57814"),
    ("57814'", "archipelago.gg:57814"),
    (":57814", "archipelago.gg:57814"),
    ("  57814\n", "archipelago.gg:57814"),
    ("archipelago.gg:57814", "archipelago.gg:57814"),
    ("archipelago.gg:archipelago.gg:57814", "archipelago.gg:57814"),
    ("/connect archipelago.gg:57814", "archipelago.gg:57814"),
    ("archipelago://Adam:pw@archipelago.gg:57814", "archipelago.gg:57814"),
    ("localhost:38281", "localhost:38281"),
    ("[::1]:38281", "[::1]:38281"),
])
def test_normalize(raw, want):
    assert normalize(raw) == want


@pytest.mark.parametrize("raw", ["abc", "", "99999", "0", "archipelago.gg:"])
def test_invalid(raw):
    with pytest.raises(InvalidAddress):
        normalize(raw)


def test_custom_default_host():
    assert normalize("38281", default_host="localhost") == "localhost:38281"
