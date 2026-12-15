"""
Backwards-compatibility shim for modules.memory.user_memory.
Canonical location: backend/modules/memory/user_memory.py
"""
import sys
from modules.memory.user_memory import *  # noqa: F401, F403
import modules.memory.user_memory as _canonical
sys.modules[__name__] = _canonical
