import os
from pathlib import Path

import platformdirs

HOME_ENV = "MULTIVERSE_TRACKER_HOME"


def data_dir() -> Path:
    """Per-user data directory, overridable with the MULTIVERSE_TRACKER_HOME env var."""
    override = os.environ.get(HOME_ENV)
    return (
        Path(override)
        if override
        else Path(platformdirs.user_data_dir("multiverse-tracker"))
    )
