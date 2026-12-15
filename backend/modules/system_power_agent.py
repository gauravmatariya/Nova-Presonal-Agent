"""
Backwards-compatibility shim for modules.system.system_power_agent.
Canonical location: backend/modules/system/system_power_agent.py
"""
import sys
from modules.system.system_power_agent import *  # noqa: F401, F403
import modules.system.system_power_agent as _canonical
sys.modules[__name__] = _canonical
