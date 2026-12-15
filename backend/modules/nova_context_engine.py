"""
Backwards-compatibility shim for modules.memory.nova_context_engine.
Canonical location: backend/modules/memory/nova_context_engine.py
"""
import sys
from modules.memory.nova_context_engine import *  # noqa: F401, F403
import modules.memory.nova_context_engine as _canonical
sys.modules[__name__] = _canonical
