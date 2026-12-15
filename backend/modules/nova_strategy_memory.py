"""
Backwards-compatibility shim for modules.memory.nova_strategy_memory.
Canonical location: backend/modules/memory/nova_strategy_memory.py
"""
import sys
from modules.memory.nova_strategy_memory import *  # noqa: F401, F403
import modules.memory.nova_strategy_memory as _canonical
sys.modules[__name__] = _canonical
