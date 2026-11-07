import importlib.util
import io
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "mvt_parity", Path(__file__).parents[1] / "tools" / "parity.py"
)
assert spec is not None and spec.loader is not None
parity = importlib.util.module_from_spec(spec)
spec.loader.exec_module(parity)
compare, parse_ut_output = parity.compare, parity.parse_ut_output


def test_parity_reports_both_sides():
    output = io.StringIO()
    assert compare({"A", "B"}, {"A", "B"}, output) == 0
    assert compare({"A", "B"}, {"A", "C"}, output) == 1
    assert "Only ours" in output.getvalue() and "Only UT" in output.getvalue()
    assert "B" in output.getvalue() and "C" in output.getvalue()


def test_parse_list_and_count_header():
    assert parse_ut_output(
        "Game: Game | Slot Name : Alice | In logic locations : 1\nMenu | Free 1\n"
    ) == {"Menu | Free 1"}
    assert parse_ut_output('["Menu | Free 1"]') == {"Menu | Free 1"}
    assert parse_ut_output("ERROR:root:Menu | Free 1") == {"Menu | Free 1"}
    assert parse_ut_output("Region | ERROR: Check") == {"Region | ERROR: Check"}


import pytest


@pytest.mark.integration
async def test_parity_collects_real_session(local_server, ap_home, tmp_path):
    import asyncio
    import os
    import sys

    from multiverse_tracker.paths import HOME_ENV

    reference = tmp_path / "ut.txt"
    reference.write_text("Menu | Free 1\nMenu | Free 2\nMenu | Junk Spot\n")
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        str(Path(__file__).parents[1] / "tools" / "parity.py"),
        "--ours-yamls",
        str(Path(__file__).parent / "fixtures" / "players"),
        "--ut-output",
        str(reference),
        "--address",
        local_server.address,
        "--name",
        "Alice",
        env={**os.environ, HOME_ENV: str(ap_home)},
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await asyncio.wait_for(process.communicate(), 20)
    assert process.returncode == 0, (stdout.decode(), stderr.decode())
    assert b"Match: 3 locations" in stdout


def _entry(name, group):
    return {"id": 1, "name": name, "region": "R", "group": group}


def test_our_set_matches_upstream_list_groups():
    # Upstream's --list prints every group except unconnected, glitched ones included.
    entries = [
        _entry("A", "default"),
        _entry("B", "hinted"),
        _entry("C", "excluded"),
        _entry("D", "glitched"),
        _entry("E", "hinted_glitched"),
        _entry("F", "excluded_glitched"),
        _entry("G", "unconnected"),
    ]
    assert parity.our_names(entries, "location") == set("ABCDEF")
    assert parity.our_names(entries, "both") == {f"R | {name}" for name in "ABCDEF"}
    assert parity.our_names(entries, "location", exclude_glitched=True) == set("ABC")
