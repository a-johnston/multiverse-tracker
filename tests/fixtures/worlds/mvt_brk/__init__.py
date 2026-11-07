"""A third-party style world whose optional dependency is missing, so it always fails to load."""

from importlib import import_module

import_module("mvt_no_such_package")
