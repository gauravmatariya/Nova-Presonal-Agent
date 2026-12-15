"""
Backwards-compatibility shim for modules.intelligence.brain.
Canonical location: backend/modules/intelligence/brain.py
"""
import sys
from modules.intelligence.brain import *  # noqa: F401, F403
import modules.intelligence.brain as _canonical
sys.modules[__name__] = _canonical
