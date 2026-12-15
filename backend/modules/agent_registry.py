"""
Backwards-compatibility shim for modules.core.agent_registry.
Canonical location: backend/modules/core/agent_registry.py
"""
import sys
from modules.core.agent_registry import *  # noqa: F401, F403
import modules.core.agent_registry as _canonical
sys.modules[__name__] = _canonical
