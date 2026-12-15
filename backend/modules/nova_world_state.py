"""
Backwards-compatibility shim for modules.memory.nova_world_state.
Canonical location: backend/modules/memory/nova_world_state.py
"""
import sys
from modules.memory.nova_world_state import *  # noqa: F401, F403
import modules.memory.nova_world_state as _canonical
sys.modules[__name__] = _canonical
