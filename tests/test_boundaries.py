import ast
import subprocess
import sys
from pathlib import Path


def test_ui_does_not_import_archipelago():
    subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; import multiverse_tracker.ui.app; "
                'assert "BaseClasses" not in sys.modules; assert "CommonClient" not in sys.modules'
            ),
        ],
        check=True,
    )


def test_qt_imports_only_in_ui():
    paths = list(
        (Path(__file__).parents[1] / "src" / "multiverse_tracker").rglob("*.py")
    )
    assert paths
    for path in paths:
        if path.parent.name == "ui":
            continue
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            modules = (
                [a.name for a in node.names]
                if isinstance(node, ast.Import)
                else ([node.module or ""] if isinstance(node, ast.ImportFrom) else [])
            )
            assert not any(m.startswith(("PySide", "PyQt")) for m in modules), path


def test_bot_does_not_import_qt_or_archipelago_before_bootstrap():
    subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; import multiverse_tracker.bot.__main__; "
                'assert "PySide6" not in sys.modules; assert "BaseClasses" not in sys.modules'
            ),
        ],
        check=True,
    )


def test_cli_help_is_headless():
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; from multiverse_tracker.cli import main; "
                'sys.argv=["multiverse-tracker", "--help"]; main()'
            ),
        ],
        capture_output=True,
        text=True,
        check=False,  # Assert on the exit status and help output together below.
    )
    assert result.returncode == 0 and "usage:" in result.stdout
