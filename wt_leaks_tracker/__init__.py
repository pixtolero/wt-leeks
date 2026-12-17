"""WT Leaks Tracker — suivi des leaks de véhicules War Thunder.

Package principal ; le point d'entrée reste `wt_leak_tracker.py` à la racine.
"""
from . import api
from .api import *  # noqa: F403
from .config import __version__

__all__ = [n for n in api.__all__ if n != "__version__"] + ["__version__"]
