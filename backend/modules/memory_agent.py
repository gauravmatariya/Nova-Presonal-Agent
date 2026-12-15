"""
Backwards-compatibility shim for modules.memory.memory_agent.
Canonical location: backend/modules/memory/memory_agent.py
"""
import sys
from modules.memory.memory_agent import *  # noqa: F401, F403
import modules.memory.memory_agent as _canonical
sys.modules[__name__] = _canonical
