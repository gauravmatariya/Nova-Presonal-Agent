"""
Backwards-compatibility shim for modules.intelligence.intelligence.
Canonical location: backend/modules/intelligence/intelligence.py
"""
import sys
from modules.intelligence.intelligence import *  # noqa: F401, F403
import modules.intelligence.intelligence as _canonical
sys.modules[__name__] = _canonical
