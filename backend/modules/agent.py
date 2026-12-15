"""
Backwards-compatibility shim for modules.core.agent.
Canonical location: backend/modules/core/agent.py
"""
import sys
from modules.core.agent import *  # noqa: F401, F403
import modules.core.agent as _canonical
sys.modules[__name__] = _canonical
