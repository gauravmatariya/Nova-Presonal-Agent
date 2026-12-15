"""
Backwards-compatibility shim for modules.memory.profile.
Canonical location: backend/modules/memory/profile.py
"""
import sys
from modules.memory.profile import *  # noqa: F401, F403
import modules.memory.profile as _canonical
sys.modules[__name__] = _canonical
