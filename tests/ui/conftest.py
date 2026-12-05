import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from multiverse_tracker.paths import HOME_ENV


@pytest.fixture(autouse=True)
def private_data_dir(tmp_path, monkeypatch):
    """Real process hosts write logs under the data directory, which must never be the user's."""
    monkeypatch.setenv(HOME_ENV, str(tmp_path))


@pytest.fixture(autouse=True)
def restore_theme(qapp):
    """Put the app's look back after tests that change it, so colors asserted elsewhere are the defaults."""
    from multiverse_tracker.ui import theme

    palette, font, colors = qapp.palette(), qapp.font(), dict(theme.COLORS)
    yield
    qapp.setPalette(palette)
    qapp.setFont(font)
    theme.COLORS.clear()
    theme.COLORS.update(colors)
