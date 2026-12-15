"""
Backwards-compatibility shim for modules.system.network_agent.
Canonical location: backend/modules/system/network_agent.py
"""
import sys
from modules.system.network_agent import *  # noqa: F401, F403
import modules.system.network_agent as _canonical
sys.modules[__name__] = _canonical
