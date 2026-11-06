import os
from pathlib import Path

import pytest

from multiverse_tracker.ap.bootstrap import ensure_archipelago, sync_worlds
from multiverse_tracker.paths import HOME_ENV

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="session")
def ap_home(request):
    """A data dir with Archipelago downloaded and the test world synced in.

    The Archipelago download is cached in pytest's cache dir, so repeated runs don't refetch it.
    """
    data = Path(request.config.cache.mkdir("multiverse-tracker-home"))
    ensure_archipelago(data)
    sync_worlds([FIXTURES / "worlds"], data)
    previous = os.environ.get(HOME_ENV)
    os.environ[HOME_ENV] = str(data)
    yield data
    if previous is None:
        del os.environ[HOME_ENV]
    else:
        os.environ[HOME_ENV] = previous
