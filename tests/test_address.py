import pytest

from multiverse_tracker.address import InvalidAddress, normalize


@pytest.mark.parametrize(
    "raw,want",
    [
        ("57814", "archipelago.gg:57814"),
        ("57814'", "archipelago.gg:57814"),
        ("'57814", "archipelago.gg:57814"),
        ("port 57814", "archipelago.gg:57814"),
        ("archipelago://Adam:pa/ss@word@localhost:38281", "localhost:38281"),
        (":57814", "archipelago.gg:57814"),
        ("  57814\n", "archipelago.gg:57814"),
        ("archipelago.gg:57814", "archipelago.gg:57814"),
        ("archipelago.gg:archipelago.gg:57814", "archipelago.gg:57814"),
        ("/connect archipelago.gg:57814", "archipelago.gg:57814"),
        ("archipelago://Adam:pw@archipelago.gg:57814", "archipelago.gg:57814"),
        ("localhost:38281", "localhost:38281"),
        ("[::1]:38281", "[::1]:38281"),
    ],
)
def test_normalize(raw, want):
    assert normalize(raw) == want


@pytest.mark.parametrize("raw", ["abc", "", "99999", "0", "archipelago.gg:"])
def test_invalid(raw):
    with pytest.raises(InvalidAddress):
        normalize(raw)


def test_huge_port_and_ipv6_without_port_are_invalid():
    for raw in ["9" * 10000, "[::1]"]:
        with pytest.raises(InvalidAddress):
            normalize(raw)


@pytest.mark.parametrize(
    "raw",
    [
        "my.server.net 38281",
        "localhost 38281",
        "localhost:38281 (room 2)",
        "localhost:38281?x=1",
        "localhost:38281:1",
        "5 7814",
    ],
)
def test_ambiguous_text_never_resolves_to_a_different_server(raw):
    with pytest.raises(InvalidAddress):
        normalize(raw)


@pytest.mark.parametrize(
    "raw,want",
    [
        ("host:38281/room@2", "host:38281"),
        ("archipelago://a:b@host:1/x@2", "host:1"),
        ("archipelago.gg:57814'", "archipelago.gg:57814"),
        ("port: 57814", "archipelago.gg:57814"),
    ],
)
def test_paths_and_stray_punctuation_keep_the_named_server(raw, want):
    assert normalize(raw) == want


def test_custom_default_host():
    assert normalize("38281", default_host="localhost") == "localhost:38281"


@pytest.mark.parametrize("raw", ["192.168.1.5", "host1", "abc123", "my-host-2"])
def test_host_without_port_is_not_redirected_to_default_host(raw):
    with pytest.raises(InvalidAddress):
        normalize(raw)
