import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from multiverse_tracker.paths import HOME_ENV


@pytest.fixture(autouse=True)
def private_data_dir(tmp_path, monkeypatch):
    """Real process hosts write logs under the data directory, which must never be the user's."""
    monkeypatch.setenv(HOME_ENV, str(tmp_path))
