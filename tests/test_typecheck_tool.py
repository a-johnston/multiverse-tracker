import importlib.util
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace

from multiverse_tracker.ap.bootstrap import AP_DIRNAME, AP_VERSION, APPROVED

ROOT = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("mvt_typecheck", ROOT / "tools" / "typecheck.py")
assert spec is not None and spec.loader is not None
typecheck = importlib.util.module_from_spec(spec)
spec.loader.exec_module(typecheck)


def test_typecheck_bootstraps_source_and_forwards_arguments_and_status(monkeypatch):
    prepared = []
    calls = []
    monkeypatch.setattr(typecheck, "ensure_archipelago", lambda *args: prepared.append(args))
    monkeypatch.setattr(sys, "argv", ["typecheck.py", "--output-format", "concise"])

    def run(command, *, cwd, check):
        calls.append((command, cwd, check))
        return SimpleNamespace(returncode=7)

    monkeypatch.setattr(typecheck.subprocess, "run", run)
    assert typecheck.main() == 7
    assert prepared == [(ROOT / ".cache", AP_VERSION, APPROVED)]
    assert calls == [
        (
            [
                sys.executable,
                "-m",
                "ty",
                "check",
                "--error-on-warning",
                ".",
                "--output-format",
                "concise",
            ],
            ROOT,
            False,
        )
    ]


def test_ty_search_path_matches_the_pinned_source_cache():
    with (ROOT / "pyproject.toml").open("rb") as stream:
        config = tomllib.load(stream)
    assert config["tool"]["ty"]["environment"]["extra-paths"] == [f".cache/{AP_DIRNAME}"]
