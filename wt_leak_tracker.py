#!/usr/bin/env python3
"""WT Leaks Tracker — suivi des leaks de véhicules War Thunder.

L'implémentation vit dans le package `wt_leaks_tracker/` ; ce fichier reste le
point d'entrée historique (installé comme `wt-leak-tracker`) et l'API publique
`import wt_leak_tracker`.
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))
try:
    from wt_leaks_tracker.cli import main
except ModuleNotFoundError:  # installé sous <prefix>/share/wt-leaks-tracker
    sys.path.insert(0, str(_HERE.parent / "share" / "wt-leaks-tracker"))
    from wt_leaks_tracker.cli import main

from wt_leaks_tracker import *  # noqa: F401,F403,E402

if __name__ == "__main__":
    sys.exit(main())
