"""
Backwards-compatibility shim for modules.memory.memory.
Canonical location: backend/modules/memory/memory.py
"""
import sys
from modules.memory.memory import *  # noqa: F401, F403
import modules.memory.memory as _canonical
sys.modules[__name__] = _canonical
